-- What each program of webhook-platform may do in the database. The job roles runs this as the owner of the tables, after
-- each migrate. It takes the two passwords as :'api' and :'worker'. Each statement here was read against webhook-platform's
-- db/*.sql at w1c-feed 41fbd87: a new table there needs a line here, or the program that uses it is refused.
begin;

select 'create role live_api' where not exists (select from pg_roles where rolname = 'live_api') \gexec
select 'create role live_worker' where not exists (select from pg_roles where rolname = 'live_worker') \gexec
alter role live_api with login password :'api' connection limit 12;
alter role live_worker with login password :'worker' connection limit 12;

-- Nothing is left over from before.
revoke all on all tables in schema public from live_api, live_worker;
grant usage on schema public to live_api, live_worker;

-- The API keeps what arrives (store.sql), says whether the inbox is there (/health/ready) and reads runs (live.sql). It never
-- sees orders, totals or schema_files, and cannot delete anything.
grant select, insert, update on inbox, conflicts to live_api;
grant select on runs to live_api;

-- The worker takes from the inbox (claim, finish, give_back, set_aside) and makes the effects (effect.sql, run.sql).
grant select, update on inbox to live_worker;
grant select, insert on orders to live_worker;
grant select, insert, update on totals, runs to live_worker;

commit;
