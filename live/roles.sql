-- Second part of the job roles, as the migration's own identity id-live-migrate, which owns the database platform and its
-- tables. In the database postgres it makes platform if it is not there; then, in platform, it gives the app (webhook-platform's
-- API and worker, one identity, one role) what it may do on the tables that exist. Run the job before the first migrate and
-- after each migrate that brings a table. Each grant was read against webhook-platform's db/*.sql at w1c-feed 41fbd87: a new
-- table there needs a line here, or the app is refused.
\set ON_ERROR_STOP 1

select 'create database platform' where not exists (select from pg_database where datname = 'platform') \gexec
\connect platform

begin;

-- Nothing is left over from before.
revoke all on all tables in schema public from "id-live-app";
grant usage on schema public to "id-live-app";

-- The API keeps what arrives (store.sql), says whether the inbox is there and reads the runs (live.sql); the worker takes from
-- the inbox (claim, finish, give_back, set_aside) and makes the effects (effect.sql, run.sql). Both are one role, so each may do
-- what the other needs. Nothing may be deleted, and schema_files belongs to the migration alone.
select format('grant select, insert, update on %I to %I', name, 'id-live-app')
  from unnest(array['inbox', 'conflicts', 'runs', 'totals']) as name where to_regclass('public.' || name) is not null \gexec
select format('grant select, insert on %I to %I', name, 'id-live-app')
  from unnest(array['orders']) as name where to_regclass('public.' || name) is not null \gexec

commit;
