-- Run once in the project's Supabase SQL editor. Safe to re-run.
begin;
create table if not exists public.cf_records (
  id uuid primary key,
  kind text not null check(kind in ('master','job','fact','settings')),
  data jsonb not null,
  rev integer not null default 1,
  created timestamptz not null default now(),
  updated timestamptz not null default now()
);
create table if not exists public.cf_versions (
  owner uuid not null references public.cf_records(id) on delete cascade,
  rev integer not null,
  doc text not null check(doc in ('resume','letter')),
  source text not null,
  saved timestamptz not null,
  primary key(owner,doc,rev)
);
alter table public.cf_records enable row level security;
-- The backend sets data.account from the verified Supabase Auth UUID.
-- Legacy records without that field are inaccessible to user sessions.
create index if not exists cf_records_account_idx
  on public.cf_records ((data->>'account'), kind, updated desc);
alter table public.cf_versions enable row level security;
revoke all on public.cf_records,public.cf_versions from public,anon,authenticated;
grant select,insert,update,delete on public.cf_records,public.cf_versions to service_role;

-- Avoid sending every source document, build log and master snapshot on navigation.
create or replace view public.cf_index with (security_invoker=true) as
  select id,kind,created,updated,rev,
    (data - array['resume','base','letter','jd','builds','analysis']) ||
    jsonb_build_object('score', data #> '{analysis,after,score}') as data
  from public.cf_records;
revoke all on public.cf_index from public,anon,authenticated;
grant select on public.cf_index to service_role;

create or replace function public.cf_keep_history() returns trigger
language plpgsql set search_path = '' as $$
declare field text;
begin
  foreach field in array array['resume','letter'] loop
    if coalesce(old.data->>field,'') <> '' and old.data->>field is distinct from new.data->>field then
      insert into public.cf_versions(owner,rev,doc,source,saved)
      values(old.id,old.rev,field,old.data->>field,old.updated);
    end if;
  end loop;
  return new;
end;
$$;
revoke execute on function public.cf_keep_history() from public,anon,authenticated;
drop trigger if exists cf_history on public.cf_records;
create trigger cf_history before update on public.cf_records
for each row execute function public.cf_keep_history();

insert into storage.buckets(id,name,public,file_size_limit) values
 ('cf-originals','cf-originals',false,10485760),
 ('cf-pdfs','cf-pdfs',false,15728640)
on conflict(id) do update set public=false,file_size_limit=excluded.file_size_limit;

-- One-time local-to-cloud copy. Never overwrite an existing library.
create or replace function public.cf_import(records jsonb, versions jsonb) returns void
language plpgsql set search_path = '' as $$
begin
  lock table public.cf_records in exclusive mode;
  if exists(select from public.cf_records) then
    raise exception 'Destination library must be empty';
  end if;
  insert into public.cf_records select * from jsonb_populate_recordset(null::public.cf_records,records);
  insert into public.cf_versions select * from jsonb_populate_recordset(null::public.cf_versions,versions);
end;
$$;
revoke execute on function public.cf_import(jsonb,jsonb) from public,anon,authenticated;
grant execute on function public.cf_import(jsonb,jsonb) to service_role;
notify pgrst,'reload schema';
commit;
