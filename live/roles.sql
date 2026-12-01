-- What the app (webhook-platform's API and worker, one identity, one role) may do in the database. The job roles runs this as
-- the server's Entra administrator, id-live-migrate, which owns the tables, after each migrate. It takes the object id of the
-- app's identity as :'app_oid'. Each statement here was read against webhook-platform's db/*.sql at w1c-feed 41fbd87: a new
-- table there needs a line here, or the app is refused.
begin;

-- The role of an Entra identity carries its name, and Azure knows it by its object id.
select * from pgaadauth_create_principal_with_oid('id-live-app', :'app_oid', 'service', false, false)
  where not exists (select from pg_roles where rolname = 'id-live-app');

-- Nothing is left over from before.
revoke all on all tables in schema public from "id-live-app";
grant usage on schema public to "id-live-app";

-- The API keeps what arrives (store.sql), says whether the inbox is there and reads the runs (live.sql); the worker takes from
-- the inbox (claim, finish, give_back, set_aside) and makes the effects (effect.sql, run.sql). Nothing may be deleted, and
-- schema_files belongs to the migration alone.
grant select, insert, update on inbox, conflicts, runs, totals to "id-live-app";
grant select, insert on orders to "id-live-app";

commit;
