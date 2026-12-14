"""Run with python -m unittest -v. No cloud credentials or personal data are used."""
import io
import json
import os
import tempfile
import unittest
import time
from uuid import uuid4
import zipfile
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

with tempfile.TemporaryDirectory() as bootstrap, patch.dict(
    os.environ, SUPABASE_SECRET_KEY="", GROQ_API_KEY="", CF_DATA_DIR=bootstrap
):
    import main as app
    import documents
    import writing
    import projects
    from storage import Store, account

MASTER = documents.resume_tex("Rae Patel\nrae@example.net\nExperience\n"
                              "• Improved reporting times by 25% using Python and SQL.\n"
                              "Skills\nPython, SQL, Excel\nEducation\nBSc")
JD = "Data Analyst at Orchard\nMust know Python, SQL, Excel and Tableau. Bachelor's degree required."


class Workflow(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.db = Store(directory.name)
        env = patch.dict(os.environ, CF_SAMPLES="0")
        env.start()
        self.addCleanup(env.stop)
        self.previous = app.db
        app.db = self.db
        self.owner = str(uuid4())
        self.other = str(uuid4())
        marker = account.set(self.owner)
        self.addCleanup(account.reset,marker)
        provider = patch.object(app.auth,"provider",side_effect=self.fake_auth)
        self.auth = provider.start()
        self.addCleanup(provider.stop)
        self.client = TestClient(app.app, base_url="http://localhost", client=("127.0.0.1", 5050),
                                 headers={"X-CareerForge": "1"})
        self.c = self.client
        self.sign_in(self.owner)
        self.c.get("/api/state").raise_for_status()

    def fake_auth(self, path, payload=None, token=None):
        if path in ("signup", "logout?scope=local"):
            return {}
        if path == "user":
            return {"id":token, "email":token+"@example.org","email_confirmed_at":"2026-01-01"}
        owner = payload.get("refresh_token") or payload["email"].split("@")[0]
        return dict(access_token=owner,refresh_token=owner,expires_at=time.time()+3600,
                    user=self.fake_auth("user", token=owner))

    def sign_in(self, owner):
        r=self.c.post("/api/auth/login",json={"email":owner+"@example.org","password":"test-only"})
        self.assertEqual(r.status_code,200)
        self.assertNotIn("access_token",r.text)
        self.assertIn("HttpOnly",r.headers["set-cookie"])

    def test_account_boundaries(self):
        master=self.upload()
        row=self.job(master)
        self.apply(row,{"resume":MASTER+"% edited"})
        first=self.c.get("/api/state").json()
        path="/api/items/"+row["id"]
        sid=self.c.cookies.get(app.auth.COOKIE)
        app.auth.sessions[sid]["tokens"]["expires_at"]=0
        self.c.get(path).raise_for_status()
        self.assertTrue(any("refresh_token" in call.args[0] for call in self.auth.call_args_list))
        self.c.post("/api/auth/logout").raise_for_status()
        for url in [path,"/api/backup","/api/state",path+"/file/resume.tex",path+"/resume/history"]:
            self.assertEqual(self.c.get(url).status_code,401)
        self.assertNotIn(sid,app.auth.sessions)
        self.sign_in(self.other)
        state=self.c.get("/api/state").json()
        self.assertNotEqual(first["settings"]["id"],state["settings"]["id"])
        self.assertEqual(state["items"],[])
        for url in [path,path+"/file/resume.tex",path+"/resume/history","/api/items/"+master["id"]+"/file/original"]:
            self.assertEqual(self.c.get(url).status_code,404)
        self.assertEqual(self.c.delete(path+"?rev=2").status_code,404)
        self.assertEqual(self.c.patch(path+"?rev=2", json={"role":"Other"}).status_code,404)
        self.assertEqual(self.c.post(path+"/resume/assist?rev=2",json={"action":"optimize"}).status_code,404)
        with zipfile.ZipFile(io.BytesIO(self.c.get("/api/backup").content)) as z:
            self.assertNotIn(row["id"],z.read("library.json").decode())
        self.sign_in(self.owner)
        self.assertEqual(len(self.c.get("/api/state").json()["items"]),2)

    def test_signup_and_verification(self):
        self.c.post("/api/auth/logout")
        creds={"email":"new@example.org","password":"example only"}
        self.assertEqual(self.c.post("/api/auth/signup",json=creds).status_code,200)
        self.assertEqual(self.c.get("/api/state").status_code,401)
        self.auth.side_effect=None
        self.auth.return_value={"user":{"id":self.other,"email":"new@example.org"}}
        self.assertEqual(self.c.post("/api/auth/login",json=creds).status_code,401)

    def tearDown(self):
        app.db = self.previous
        writing.completion.cache_clear()
        self.c.close()

    def upload(self, filename="Data.tex", data=MASTER.encode()):
        return self.c.post("/api/upload", files={"file": (filename, data)}).raise_for_status().json()

    def job(self, master):
        info = self.c.post("/api/identify", json={"jd": JD}).json()
        self.assertEqual(info, {"company": "Orchard", "role": "Data Analyst"})
        return self.c.post("/api/jobs", json={**info, "master": master["id"], "jd": JD,
                            "day": "2026-12-13", "deadline": "2026-12-18"}).raise_for_status().json()

    def apply(self, row, body):
        return self.c.patch(f"/api/items/{row['id']}?rev={row['rev']}", json=body).raise_for_status().json()

    def test_import_versions_and_isolation(self):
        docx = io.BytesIO()
        with zipfile.ZipFile(docx, "w") as z:
            z.writestr("word/document.xml", '<w:document xmlns:w="urn:test"><w:p><w:r><w:t>Rae Patel</w:t></w:r></w:p></w:document>')
        self.assertIn("Rae Patel", self.upload("master.docx", docx.getvalue())["data"]["resume"])
        master = self.upload()
        one, two = self.job(master), self.job(master)
        self.assertNotEqual(one["id"], two["id"])
        master = self.apply(master, {"resume": MASTER.replace("Patel", "Changed"), "name": "New name"})
        self.assertEqual(self.db.history(master["id"], "resume")[0]["source"], MASTER)
        one = self.apply(one, {"notes":"Ask about remote work", "status":"Applied", "resume": MASTER+"% extra"})
        self.assertEqual(one["data"]["base"], MASTER)
        self.assertEqual(self.db.get(two["id"])["data"]["notes"], "")
        self.assertEqual(self.c.patch("/api/items/"+one["id"]+"?rev=1", json={"notes":"oops"}).status_code, 409)
        self.assertEqual(self.c.patch("/api/items/"+one["id"]+"?rev=2",json={"base":"oops"}).status_code, 400)
        copied = self.c.post("/api/items/"+master["id"]+"/copy").json()
        self.assertEqual(copied["data"]["resume"], master["data"]["resume"])
        self.assertEqual(self.c.delete("/api/items/"+master["id"]+"?rev=2").status_code, 200)
        self.assertEqual(self.db.get(two["id"])["data"]["base"], MASTER)
        self.assertFalse(self.db.history(master["id"], "resume"))

    @unittest.skipUnless(documents.compiler(), "Install Tectonic or TeX Live")
    def test_end_to_end_real_compiler(self):
        row = self.job(self.upload())
        path = "/api/items/" + row["id"]
        self.assertIn("Tableau", row["data"]["analysis"]["before"]["missing"])
        for doc, action in [("resume","optimize"), ("letter","letter")]:
            suggestion = self.c.post(f"{path}/{doc}/assist?rev={row['rev']}",json={"action":action}).raise_for_status().json()
            row = self.c.post(f"{path}/accept/{suggestion['token']}").raise_for_status().json()
            row = self.c.post(f"{path}/{doc}/compile?rev={row['rev']}").raise_for_status().json()
            self.assertTrue(row["data"]["builds"][doc]["ok"],row["data"]["builds"][doc]["log"])
            pdf = self.c.get(f"{path}/file/{doc}.pdf").raise_for_status().content
            self.assertTrue(pdf.startswith(b"%PDF"))
            self.assertEqual(self.c.get(f"{path}/file/{doc}.tex").content.decode(),row["data"][doc])
            if doc=="resume":
                self.assertIn("Patel",self.upload("readback.pdf",pdf)["data"]["resume"])
        backup = self.c.get("/api/backup").raise_for_status()
        with zipfile.ZipFile(io.BytesIO(backup.content)) as archive:
            self.assertEqual(sum(p.startswith("cf-pdfs/") for p in archive.namelist()), 2)
            self.assertIn("library.json", archive.namelist())
        row = self.apply(row, {"resume": MASTER.replace("Rae", r"\undefinedcommand")})
        self.assertEqual(self.c.get(path+"/file/resume.pdf").status_code,409)
        row = self.c.post(f"{path}/resume/compile?rev={row['rev']}").json()
        self.assertFalse(row["data"]["builds"]["resume"]["ok"])
        self.assertTrue(self.c.get(path+"/file/letter.pdf").content.startswith(b"%PDF"))

    @unittest.skipUnless(documents.compiler(), "Install Tectonic or TeX Live")
    def test_resume_unicode_boilerplate(self):
        source = MASTER.replace(r"\begin{document}", "\\input{glyphtounicode}\n"
                                "\\pdfgentounicode=1\n\\begin{document}")
        pdf, log = documents.compile_tex(source)
        self.assertTrue(pdf, log)
        for bad in [r"\input{other}", r"\input{glyphtounicode/private}", r"\input{glyphtounicode}\input{other}"]:
            with self.assertRaises(app.HTTPException):
                documents.compile_tex(source.replace(r"\input{glyphtounicode}", bad))

    def test_private_access_and_rejections(self):
        for headers in [{"host":"public.example"}, {"origin":"https://attacker.example"}, {"sec-fetch-site":"cross-site"}]:
            self.assertEqual(self.c.get("/api/state", headers=headers).status_code,403)
        self.assertFalse(app.allowed("8.8.8.8"))
        self.assertEqual(self.c.get("/.env").status_code,404)
        self.assertEqual(self.c.post("/api/upload", files={"file":("a.pdf",b"bad")}).status_code,400)
        self.assertEqual(self.c.post("/api/upload", files={"file":("a.exe",b"bad")}).status_code,400)
        for s in [r"\input{file}",r"\write18{echo}",r"\openin1=file",r"\includegraphics{asset}"]:
            with self.assertRaises(app.HTTPException):
                documents.compile_tex(s)

    def test_verified_facts_and_groq_contract(self):
        fact = self.c.post("/api/facts",json={"category":"Project","name":"Pipeline","text":"Migrated to Python."}).json()
        row = self.job(self.upload())
        row = self.apply(row, {"resume": MASTER + "\n% invented-draft-only"})
        key = next(k for k, v in writing.slots(MASTER).items() if "25" in v[1])
        response = {"edits": {key:"Cut reporting times by 25% using **Python** and SQL."}, "assessment":"Check the degree requirement.",
                    "matches":[{"keyword":"Tableau", "evidence":"nonexistent evidence"}]}
        def complete(*args, **kw):
            return httpx.Response(200, json={"choices":[{"message":{"content":json.dumps(response)},"finish_reason":"stop"}]})
        with patch.object(writing,"KEY","test"), patch("writing.httpx.post", side_effect=complete) as post:
            for _ in range(2):
                r = self.c.post(f"/api/items/{row['id']}/resume/assist?rev=2",json={"action":"optimize"}).raise_for_status().json()
                self.assertEqual(r["analysis"]["evidence"],[])
            self.assertEqual(post.call_count,1)
            content = json.loads(post.call_args.kwargs["json"]["messages"][1]["content"])
            self.assertEqual(content["master"],writing.clean_body(MASTER))
            self.assertIn(r"\textbf{Python}", r["tex"])
            self.assertTrue(r["tex"].endswith("% invented-draft-only"))
            self.assertNotIn("invented-draft-only",str(content))
            self.assertIn("Pipeline",str(content["verified_facts"]))
            response["edits"][key] = "Cut reporting times by 88%."
            writing.completion.cache_clear()
            self.assertEqual(self.c.post(f"/api/items/{row['id']}/resume/assist?rev=2",json={"action":"optimize"}).status_code,422)
        self.assertEqual(self.c.delete(f"/api/items/{fact['id']}?rev=1").status_code,200)

    def test_template_preserved(self):
        src = r"""\documentclass{article}
\newcommand{\resumeItem}[1]{\item #1}
\begin{document}
\href{https://example.net}{Contact the applicant here}
\section{Experience}
  \resumeItem{Built a \textbf{Python} tool for monthly reports.}
\end{document}"""
        d = {"resume":src, "base":src, "jd":JD, "company":"Orchard", "role":"Analyst"}
        with patch.object(writing,"KEY","test"), patch.object(writing,"completion",return_value={
                "edits":{"2":"bad","4":"bad","6":"Automated monthly reports with **Python**."}}) as mocked:
            result = writing.suggest(d,"rewrite","resume","Optimize according to JD",[])
            self.assertEqual(result["tex"], src.replace(r"Built a \textbf{Python} tool for monthly reports.",
                                                        r"Automated monthly reports with \textbf{Python}."))
            payload = mocked.call_args.args[1]
            self.assertEqual(payload.count("monthly reports"),1)
            self.assertNotIn("documentclass",payload)
            self.assertNotIn("https://",payload)

    def test_letter_retry_and_size(self):
        d = {"resume":MASTER, "base":MASTER, "jd":JD*100, "company":"Orchard", "role":"Analyst"}
        result={"paragraphs":["I am applying for the analyst role.", "I built reports with Python. "*65, "Thank you."]}
        ok = httpx.Response(200,json={"choices":[{"message":{"content":json.dumps(result)},"finish_reason":"stop"}]})
        responses = [httpx.Response(413),httpx.Response(429,headers={"Retry-After":"9"}),ok]
        with patch.object(writing,"KEY","test"),patch("writing.httpx.post",side_effect=responses) as post,patch("writing.time.sleep") as sleep:
            s=writing.suggest(d,"letter","letter","",[])
            self.assertIn("Dear Orchard hiring team",s["tex"])
            self.assertIn("Rae Patel",s["tex"])
            sleep.assert_called_once_with(11)
            bodies=[c.kwargs["json"] for c in post.call_args_list]
            self.assertLess(len(str(bodies[-1])),len(str(bodies[0])))
            self.assertEqual(bodies[-1]["max_completion_tokens"],writing.LIMITS["letter"])

    def test_keyword_evidence_and_cosmetic_edits(self):
        self.assertFalse(writing.meaningful("Built **API** tools.", "Built API tools!"))
        self.assertTrue(writing.meaningful("Built API tools.", "Built a REST API for monthly reports."))
        self.assertTrue(writing.supported("Designed a Spring Boot REST API", "back-end"))
        self.assertFalse(writing.supported("Deployed an app on AWS", "distributed systems"))
        self.assertFalse(writing.supported("Trained a CNN", "LLM inference"))
        self.assertTrue(writing.unsupported("I led a service with millions of requests.", "Developed a web app."))
        self.assertFalse(writing.unsupported("I would explore caching.", "Built a web app.", "Explore caching."))
        self.assertTrue(writing.unsupported("I built a caching service.", "Built a web app.", "Explore caching."))
        self.assertEqual(writing.numbers("over 70 percent"),writing.numbers("70%+"))
        self.assertEqual(writing.numbers("more than 450 problems"),writing.numbers("450+ problems"))

    def test_repeated_optimization(self):
        src = r"""\begin{document}
\resumeItem{Cut paperwork by \textbf{\textgreater{}70\%} for the inspection team.}
\textbf{Languages:} Python, Java, JavaScript, SQL, Dart\\
\end{document}"""
        fields = writing.slots(src)
        self.assertIn("2", fields)
        tex, edits = writing.apply_edits(src,fields,{"3":"Languages: Java, Python, SQL, JavaScript, Dart"})
        self.assertEqual(tex.count("Languages:"),1)

    def test_project_review_and_removal(self):
        src = documents.resume_tex("Alex Example\nProjects\nInventory Service\n"
                                   "- Built a Python service using SQL.\nSales Dashboard\n"
                                   "- Built a Tableau dashboard for sales.\nSkills\nPython, SQL, Excel")
        master = self.upload(data=src.encode())
        job = self.job(master)
        path = f"/api/items/{job['id']}"
        url = path + "/resume/assist?rev=1"
        one,two = projects.blocks(src)
        reviews = {str(two["id"]):{"remove":True,"reason":"Limited fit."}, "999":{"remove":True}}
        with patch.object(writing,"KEY","test"), patch.object(writing,"completion",return_value={"reviews":reviews}):
            items = self.c.post(url,json={"action":"projects"}).raise_for_status().json()["projects"]
        self.assertEqual([x["remove"] for x in items],[False,True])
        for ids in [[], [999], [one["id"],two["id"]]]:
            self.assertEqual(self.c.post(url,json={"action":"prune","project_ids":ids}).status_code,422)
        suggestion = self.c.post(url,json={"action":"prune","project_ids":[two["id"]]}).raise_for_status().json()
        self.assertIn("Tableau",suggestion["analysis"]["after"]["missing"])
        self.assertEqual(self.db.get(job["id"])["data"]["resume"],src)
        saved = self.c.post(path+"/accept/"+suggestion["token"]).raise_for_status().json()
        self.assertNotIn("Sales Dashboard",saved["data"]["resume"])
        self.assertIn("Inventory Service",saved["data"]["resume"])
        self.assertIn("Excel",saved["data"]["resume"])
        self.assertEqual(self.db.get(master["id"])["data"]["resume"],src)
        self.assertEqual(self.db.history(job["id"],"resume")[0]["source"],src)

    def test_custom_project_boundaries(self):
        heading = r"""\resumeProjectHeading
{\textbf{NAME} $|$ \emph{Tech}
\resumeLink{https://example.org/NAME}{Code}}{2026}
\resumeItemListStart
\resumeItem{Built a NAME application.}
\resumeItemListEnd
"""
        start = "\\section{Projects}\r\n\\resumeSubHeadingListStart\r\n"
        end = "\\resumeSubHeadingListEnd\n\\section{Skills}\nPython\n\\end{document}\n"
        first,second = (heading.replace("NAME",n) for n in ("Inventory","Analytics"))
        src = start + first + second + end
        result,changes = projects.remove(src,[3])
        self.assertEqual(result,start+second+end)
        self.assertEqual(projects.retained_master(src,result),result)
        self.assertEqual(changes[0]["before"],first)
        broken = src.replace(r"\resumeItemListEnd","",1)
        self.assertEqual([p["title"] for p in projects.blocks(broken)],["Analytics"])

    def test_in_place_keyword_retry(self):
        src = documents.resume_tex("Alex Example\nSummary\nFull-stack engineer building web apps.\nProjects\n"
                                   "Inventory Service\n- Created a service with JWT authentication.\n"
                                   "- Wrote pytest tests for stock changes.\n"
                                   "Sales Dashboard\n- Built a Tableau dashboard for sales.")
        old = writing.LEGACY_GOAL + "Explore Go and testing." + "\\par\n"
        draft = src.replace(documents.END,old+documents.END)
        data = dict(base=src,resume=draft,jd="Go, software development, security, testing, Tableau")
        keys = {v[1]:k for k,v in writing.slots(src).items()}
        summary,auth,tests = [next(k for t,k in keys.items() if word in t) for word in ("Full-stack","JWT","pytest")]
        first = {"edits":{summary:"Full-stack engineer focused on software development.",
                          auth:"Used Tableau for security with JWT authentication."},
                 "objectives":["Explore Go."]}
        retry = {"edits":{auth:"Improved service security with JWT authentication.",
                          tests:"Automated testing of stock changes using pytest."}}
        with patch.object(writing,"KEY","test"), patch.object(writing,"completion",side_effect=[first,retry]) as calls:
            result=writing.suggest(data,"optimize","resume","",[])
        payload = json.loads(calls.call_args_list[1].args[1])
        self.assertIn(auth,payload["line_context"]["Projects / Inventory Service"])
        self.assertEqual(payload["editable_draft"][summary],first["edits"][summary])
        self.assertIn("security",payload["missing_jd_keywords"])
        self.assertEqual(result["analysis"]["after"]["missing"],["Go"])
        self.assertNotIn("Career objectives",result["tex"])
        self.assertEqual(result["tex"].count("Tableau"),1)
        self.assertIn("Automated testing",result["tex"])
        self.assertEqual(result["tex"].count(r"\section"),src.count(r"\section"))

    def test_letter_expansion(self):
        row = {"base":MASTER,"resume":MASTER,"company":"Orchard","role":"Data Analyst","jd":JD}
        first = {"paragraphs":["I built reports.", "Thank you."]}
        second = {"paragraphs":["I built reports with Python. "*12 for i in range(5)]}
        with patch.object(writing,"KEY","test"),patch.object(writing,"completion",side_effect=[first,second]) as calls:
            result = writing.suggest(row,"letter","letter","",[])
            self.assertIn("320-370",calls.call_args.args[1])
            self.assertNotIn("Data Analyst at Orchard",result["tex"])
            self.assertIn("Dear Orchard hiring team",result["tex"])
            self.assertIn("rae@example.net",result["tex"])
            self.assertEqual(result["tex"].count("I built reports"),60)

    def test_cloud_http_and_backoff(self):
        log=[]
        def mock(req):
            log.append(req)
            return httpx.Response(200,json=[])
        with patch.dict(os.environ,SUPABASE_URL="https://example.invalid",SUPABASE_SECRET_KEY="sb_secret_example"):
            store=Store()
            store.client.close()
            store.client=httpx.Client(base_url="https://example.invalid",transport=httpx.MockTransport(mock),
                                      headers={"apikey":"sb_secret_example"})
            self.assertEqual(store.rows(),[])
            store.put("cf-pdfs/one",b"pdf","application/pdf")
            store.read("cf-pdfs/one")
            self.assertEqual(log[-1].url.path,"/storage/v1/object/authenticated/cf-pdfs/one")
            self.assertEqual(log[-2].content,b"pdf")
            store.client.close()
        with patch.object(writing,"KEY","test"),patch("writing.httpx.post",return_value=httpx.Response(429)):
            with self.assertRaises(app.HTTPException) as e:
                writing.completion("identify","{}")
            self.assertEqual(e.exception.status_code,429)

    def test_keywords_and_evidence(self):
        vacancy = "Web Engineer at Papertrail\nBuild accessible tools with TypeScript, JavaScript and HTML."
        terms = writing.keywords(vacancy, "Papertrail")
        self.assertNotIn("papertrail", terms)
        self.assertIn("TypeScript", terms)
        self.assertNotIn("Java", terms)
        data = {"jd":"Python, Tableau, SQL", "base":MASTER}
        before = writing.analyze(data, MASTER)
        related = writing.analyze(data, MASTER, {"matches":[{"keyword":"Tableau","evidence":"Improved reporting times"}]})
        self.assertGreater(related["after"]["score"], before["after"]["score"])
        self.assertLess(related["after"]["score"], 100)

    def test_optimization_keyword_coverage(self):
        dense_jd = ("Python, Java, SQL, React, AWS, Docker, Git, REST, Linux, Redis, "
                    "Kubernetes, Terraform, observability, observability, SLOs, SLOs, IAM")
        terms = writing.keywords(dense_jd)
        self.assertIn("observability", terms)
        self.assertIn("slos", terms)
        self.assertIn("IAM", terms)
        self.assertTrue(writing.supported("Automated deployments with GitHub Actions and pytest", "CI/CD"))
        self.assertTrue(writing.supported("Automated deployments with GitHub Actions and pytest", "unit testing"))
        self.assertTrue(writing.supported("Built FastAPI endpoints", "APIs"))
        self.assertTrue(any("Python, SQL, Excel" in v[1] for v in writing.slots(MASTER).values()))
        ctx = writing.prompt_data({"resume": MASTER, "jd": JD, "company": "Orchard", "role": "Data Analyst"},
                                  MASTER, "optimize", "resume", "", [], writing.slots(MASTER))
        self.assertIn("missing_jd_keywords", ctx)
        self.assertIn("Tableau", ctx["missing_jd_keywords"])


if __name__=="__main__":
    unittest.main()


