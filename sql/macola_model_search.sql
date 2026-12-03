/* Macola model search — READ-ONLY. Lists BOM parents that start with a prefix.
   Parameter (pyodbc "?"): the prefix the user typed, e.g. '4HTE'. The tool
   appends '%' and escapes LIKE wildcards before passing it.
   item_no is left-justified CHAR(30), so LIKE 'prefix%' works without trimming
   and can use the index (well under a second in discovery). */
SELECT DISTINCT TOP 200
       LTRIM(RTRIM(b.item_no))     AS model,
       LTRIM(RTRIM(i.item_desc_1)) AS desc_1,
       LTRIM(RTRIM(i.item_desc_2)) AS desc_2,
       LTRIM(RTRIM(i.prod_cat))    AS prod_cat,
       i.activity_cd               AS item_activity_cd
FROM bmprdstr_sql b
LEFT JOIN imitmidx_sql i ON LTRIM(RTRIM(i.item_no)) = LTRIM(RTRIM(b.item_no))
WHERE b.item_no LIKE ? ESCAPE '\'
ORDER BY model;
