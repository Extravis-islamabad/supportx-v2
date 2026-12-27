### 2026-12-26 — Report pickers name every field, never its code (VMQA-76, lane A)

**Why.** VMQA-76 (HIGH, blocks BID-054's on-screen pass): "Assets by product type" showed
"Group by: product_type_id". Asset and CMDB fields were on none of the console's offered-field
lists, so a built-in grouping by one wasn't among the picker's options. Ant Design then shows the
selected value as it is. The labels existed. The same gap meant asset reports couldn't be
regrouped at all.

**Changed.**
- `names.ts`:
  - the asset, CMDB item and relationship sources offer every field the server lists (it
    already decides each source's fields per viewer, money only with the right);
  - a field with no label reads "Unknown value", never its code.
- `ReportPage.tsx`: the group-by and then-by pickers render the selected value through labels
  (`labelRender`), so a saved report's grouping that the picker no longer offers still reads as
  a name.
- `RecordsView.tsx`: a column header falls back to the field's label before the server's headers
  arrive, never to the code.

**Tests.**
- `tests/test_report_field_names.py`:
  - every built-in report's groupings and columns (104 reports, 13 sources) have a label in en,
    ar and ur;
  - so does every field the asset and CMDB sources offer.
- Vitest:
  - "Assets by product type" reads "Product type" and offers the asset's own fields;
  - a saved grouping by an unlabelled field reads "Unknown value".
