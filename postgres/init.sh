#!/bin/sh
# Runs only on the FIRST start (empty data volume).
# One database + one dedicated user per microservice (database-per-service pattern).
set -e

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres <<-EOSQL
    CREATE USER users_svc WITH PASSWORD '$USERS_DB_PASSWORD';
    CREATE DATABASE users_db OWNER users_svc;
    REVOKE ALL ON DATABASE users_db FROM PUBLIC;

    CREATE USER orders_svc WITH PASSWORD '$ORDERS_DB_PASSWORD';
    CREATE DATABASE orders_db OWNER orders_svc;
    REVOKE ALL ON DATABASE orders_db FROM PUBLIC;
EOSQL
