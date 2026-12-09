/* ============================================================================
   Macola multi-level BOM explosion — READ-ONLY (SELECT only).
   Verified in Phase 1 discovery: with active_path = 1 it reproduces the
   printed Macola indented BOM report line for line (same lines, same order,
   same quantities and units) for the reference model.

   Parameters (pyodbc "?" placeholders, in this order):
     1. the top model item number, exactly as stored in Macola (with dashes),
        e.g. from the model search query;
     2. the as-of date (plan 9.6): lines count as active when they are in date
        on that day, as text 'YYYYMMDD'. Pass None for today.

   Notes
   - Item numbers are CHAR(30), left-justified, padded with trailing spaces,
     and stored WITH dashes. Keep them as text. The comparison tool removes
     dashes (and leading zeros) only when matching to SAP numbers.
     No leading spaces were found, so joins compare item_no directly (SQL Server
     ignores trailing spaces in =); LTRIM(RTRIM()) in a join made it ~10x slower.
   - All lines are returned, including obsolete / not-yet-effective ones and
     everything beneath them; active_path = 1 marks the lines the printed
     report shows (activity_fg = 'A' and in date on the as-of date, on every
     level of the path).
   - active_same_component = how many active lines under the same parent carry
     the same component; above 1 is an anomaly to flag (e.g. a component entered
     twice with different start dates).
   - qty_extended = quantity per ONE top model (the printed report shows this).
   - Macola has no explicit phantom flag (kit_feat_fg is empty). Phantom
     evidence = manufactured (pur_or_mfg = 'M') + not stocked (stocked_fg = 'N')
     + has components; prod_cat '099' is the usual GRP category.
   ============================================================================ */
WITH params AS (
    SELECT CAST(? AS char(30)) AS model,
           CAST(COALESCE(CAST(? AS date), CAST(GETDATE() AS date)) AS datetime) AS as_of
),
bom AS (
    SELECT
        CAST(1 AS int)                                   AS lvl,
        LTRIM(RTRIM(b.item_no))                          AS parent,
        b.seq_no,
        LTRIM(RTRIM(b.comp_item_no))                     AS component,
        CAST(b.qty_per_par AS decimal(18,6))             AS qty_per_parent,
        CAST(b.qty_per_par AS decimal(18,6))             AS qty_extended,
        LTRIM(RTRIM(b.mfg_uom))                          AS line_uom,
        b.activity_fg, b.effectivity_dt, b.obsolete_dt,
        b.backflush_fg, b.bulk_issue_fg, b.scrap_factor,
        b.ID                                             AS line_id,
        CAST(CASE WHEN b.activity_fg = 'A'
                   AND (b.effectivity_dt IS NULL OR b.effectivity_dt <= prm.as_of)
                   AND (b.obsolete_dt    IS NULL OR b.obsolete_dt    >  prm.as_of)
                  THEN 1 ELSE 0 END AS int)              AS active_path,
        CAST(RIGHT('0000' + CAST(b.seq_no AS varchar(5)), 5) AS varchar(4000)) AS sort_key,
        CAST(LTRIM(RTRIM(b.comp_item_no)) AS varchar(4000))                   AS path
    FROM bmprdstr_sql b
    CROSS JOIN params prm
    WHERE b.item_no = prm.model
    UNION ALL
    SELECT
        p.lvl + 1,
        LTRIM(RTRIM(c.item_no)),
        c.seq_no,
        LTRIM(RTRIM(c.comp_item_no)),
        CAST(c.qty_per_par AS decimal(18,6)),
        CAST(p.qty_extended * c.qty_per_par AS decimal(18,6)),
        LTRIM(RTRIM(c.mfg_uom)),
        c.activity_fg, c.effectivity_dt, c.obsolete_dt,
        c.backflush_fg, c.bulk_issue_fg, c.scrap_factor,
        c.ID,
        CAST(CASE WHEN p.active_path = 1 AND c.activity_fg = 'A'
                   AND (c.effectivity_dt IS NULL OR c.effectivity_dt <= prm.as_of)
                   AND (c.obsolete_dt    IS NULL OR c.obsolete_dt    >  prm.as_of)
                  THEN 1 ELSE 0 END AS int),
        CAST(p.sort_key + '.' + RIGHT('0000' + CAST(c.seq_no AS varchar(5)), 5) AS varchar(4000)),
        CAST(p.path + ' > ' + LTRIM(RTRIM(c.comp_item_no)) AS varchar(4000))
    FROM bom p
    JOIN bmprdstr_sql c ON c.item_no = p.component   -- no trim: keeps the index usable
    CROSS JOIN params prm
    WHERE p.lvl < 15
)
SELECT
    bom.lvl, bom.sort_key, bom.path, bom.parent, bom.seq_no, bom.component,
    LTRIM(RTRIM(i.item_desc_1))  AS desc_1,
    LTRIM(RTRIM(i.item_desc_2))  AS desc_2,
    bom.qty_per_parent, bom.qty_extended,
    bom.line_uom, LTRIM(RTRIM(i.uom)) AS item_uom,
    bom.activity_fg, bom.effectivity_dt, bom.obsolete_dt, bom.active_path,
    SUM(bom.active_path) OVER (PARTITION BY bom.lvl, LEFT(bom.sort_key, LEN(bom.sort_key) - 5), bom.component)
                                 AS active_same_component,
    (SELECT as_of FROM params)   AS as_of,
    bom.backflush_fg, bom.bulk_issue_fg, bom.scrap_factor,
    LTRIM(RTRIM(i.prod_cat))     AS prod_cat,
    i.pur_or_mfg, i.stocked_fg, i.controlled_fg,
    i.activity_cd                AS item_activity_cd,
    CASE WHEN EXISTS (SELECT 1 FROM bmprdstr_sql x
                      WHERE x.item_no = bom.component)
         THEN 1 ELSE 0 END       AS has_children,
    CASE WHEN i.item_no IS NULL THEN 1 ELSE 0 END AS missing_item_master,
    bom.line_id
FROM bom
LEFT JOIN imitmidx_sql i ON i.item_no = bom.component
ORDER BY bom.sort_key
OPTION (MAXRECURSION 20);
