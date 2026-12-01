-- First part of the job roles, as the server's Entra administrator id-live-admin, in the database postgres, where Azure's
-- functions for Entra roles live. It makes the roles of the migration and of the app, each named as its identity and known to
-- Azure by the identity's object id, and lets the migration make its own database. Nothing else is done as administrator.
\set ON_ERROR_STOP 1

select * from pgaadauth_create_principal_with_oid('id-live-migrate', :'migrate_oid', 'service', false, false)
  where not exists (select from pg_roles where rolname = 'id-live-migrate');
select * from pgaadauth_create_principal_with_oid('id-live-app', :'app_oid', 'service', false, false)
  where not exists (select from pg_roles where rolname = 'id-live-app');

alter role "id-live-migrate" createdb;
