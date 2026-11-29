-- Runs once, on first start of an empty target-db volume.
-- Creates the (empty) fictional company databases; target-seed loads them.
-- Keep the last line in sync with the healthcheck in compose.yml.
CREATE DATABASE rawabi_retail ENCODING 'UTF8' TEMPLATE template0;
CREATE DATABASE shifa_clinic ENCODING 'UTF8' TEMPLATE template0;
CREATE DATABASE masar_fintech ENCODING 'UTF8' TEMPLATE template0;
CREATE DATABASE nawras_telecom ENCODING 'UTF8' TEMPLATE template0;
CREATE DATABASE manara_schools ENCODING 'UTF8' TEMPLATE template0;
CREATE DATABASE qafila_logistics ENCODING 'UTF8' TEMPLATE template0;
