-- First part of the job roles, as the server's Entra administrator id-live-admin. In the database postgres, where Azure's
-- functions for Entra roles live, it makes the roles of the migration and of the app, each named as its identity and known to
-- Azure by the identity's object id, and the database platform. In platform it lets the migration make tables. It changes no
-- role's attributes, which PostgreSQL 16 and later allow only to a role's own administrators.
\set ON_ERROR_STOP 1

select * from pgaadauth_create_principal_with_oid('id-live-migrate', :'migrate_oid', 'service', false, false)
  where not exists (select from pg_roles where rolname = 'id-live-migrate');
select * from pgaadauth_create_principal_with_oid('id-live-app', :'app_oid', 'service', false, false)
  where not exists (select from pg_roles where rolname = 'id-live-app');

select 'create database platform' where not exists (select from pg_database where datname = 'platform') \gexec
\connect platform

-- Since PostgreSQL 15 nobody but the database's owner may make tables in public, and only the schema's owner, which is this
-- administrator, may let others use it. The migration may make tables, so they are its own; the app may only use the schema.
grant usage, create on schema public to "id-live-migrate";
grant usage on schema public to "id-live-app";
