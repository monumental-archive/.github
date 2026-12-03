-- The proof's catalog snapshot (#1324, #2191): one row per member of
-- the extension psql's `ext` names, read from pg_depend with per-kind
-- definitions, since pg_dump cannot see extension members.
-- release/pgrx/upgrade-proof.sh reads it for the upgraded and the fresh
-- database and compares the two. prokind, typtype and typcategory are
-- "char", which has no || of its own: uncast, the query dies at parse
-- time, so each is cast to text, and typlen with them.
SELECT
    pg_identify_object(d.classid, d.objid, 0)::text
    || ' | '
    || CASE
        WHEN d.classid = 'pg_proc'::regclass AND p.prokind = 'f'
            THEN pg_get_functiondef(d.objid)
        WHEN d.classid = 'pg_proc'::regclass
            THEN
                p.prokind::text
                || ':'
                || pg_get_function_identity_arguments(d.objid)
        WHEN d.classid = 'pg_type'::regclass
            THEN
                t.typtype::text
                || ':'
                || t.typlen::text
                || ':'
                || t.typcategory::text
                || ':' || t.typinput::text || ':' || t.typoutput::text
        ELSE ''
    END
FROM pg_depend AS d
LEFT JOIN pg_proc AS p ON d.classid = 'pg_proc'::regclass AND d.objid = p.oid
LEFT JOIN pg_type AS t ON d.classid = 'pg_type'::regclass AND d.objid = t.oid
WHERE
    d.refclassid = 'pg_extension'::regclass
    AND d.refobjid = (
        SELECT e.oid FROM pg_extension AS e
        WHERE e.extname = :'ext'
    )
    AND d.deptype = 'e'
ORDER BY 1
