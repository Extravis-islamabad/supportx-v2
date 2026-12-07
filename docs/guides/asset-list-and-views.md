# The asset list, views and linked records

What asset managers and technicians use since WP-049b session 4a (parity 07 REQ-AST-044, 045,
046 and 047).

## The product type tree

- Beside the asset list, the **Product types** tree shows every type with how many assets it
  holds, counting the types below it. Choose a type to list it and every type below it: choosing
  **Computer** lists workstations, laptops and servers; choosing **Workstation** lists only
  workstations. **All types** clears the choice.
- The counts follow the view you picked (for example, only the assets in stock) and only count
  assets you are allowed to see.
- The tree works from the keyboard: Tab moves into it, the Up and Down arrows move between rows,
  Right opens a type or moves to its first type below, Left closes it or moves up to its parent
  (the other way round in Arabic and Urdu), Home and End go to the first and last row, and Enter
  or Space choose the row.
- On a phone the tree sits above the list.

## Views

- The **View** box on the toolbar offers the built-in views: all assets, my assets (those you
  hold), assets in stock, loanable assets, warranty ending soon (within the next 90 days, or the
  warranty notice days in the asset settings when those are longer), scan failures (assets
  whose latest scan failed) and recently discovered (assets discovery found in the last 30
  days). Recently discovered stays empty until discovery is set up; the list says so.
- **Views** opens the views drawer. There you can:
  - **star a view** to make it a favourite: favourites come first in the View box;
  - **save the list as it is filtered now** (the type chosen in the tree, the search and the
    columns shown) as a view of your own, with a name; opening the view later shows those
    columns;
  - **rename** a view you saved: if you changed it in another window first, the drawer says so
    and keeps the name you typed, and saving again renames it;
  - **remove** a view you saved.
- Your views, stars, columns and column widths are yours only. They follow you to your other windows at
  once.
- The list's link keeps the view and the type, so you can bookmark or share it. Whoever opens it
  still sees only the assets they are allowed to see.

## Filtering by a custom field

- **Custom field** on the toolbar narrows the list to the assets whose custom field holds a
  value. Pick a field, then the value:
  - a pick list or multiple choice: choose one or more of its values (an asset matches when it
    holds any of them);
  - yes/no: Yes or No;
  - a number: the number it equals;
  - a date: the day (for a date and time, any time on that day, in your time);
  - text, e-mail, phone or link: any part of it, in any case.
- Only fields in use are offered: retired fields, fields marked sensitive and person fields are
  not (a person field cannot be filtered on yet).
- The condition is added to your view, the type chosen in the tree and your search. **Save the
  list as it is filtered now** keeps it in the view, the export takes it, and **Select all
  matching assets** counts it.
- If the field is removed or retired while you use it, the condition is cleared and the list
  tells you so.
- Clear the field box to go back to the whole list. A richer filter builder for the asset list
  is planned after Release 1.

## Columns

- Until you choose otherwise, the list shows the asset tag, name, user, department, parent
  asset, product, product type, site, serial number and state.
- **Columns** (beside **Views**) opens the column chooser for the view you are on:
  - **Add a column**: search the other columns (barcode or QR value, location, acquired on,
    warranty ends on, expires on, cost centre, GL code, loanable, added on, last changed) and add
    one. People who may see asset costs can also add the purchase price, purchase tax and
    purchase total; nobody else is offered them or sees them, even in a view that kept them.
  - **Move a column earlier or later** with its arrow buttons, or **remove** it. The asset tag
    always comes first, and the name always shows.
  - **Default columns** goes back to the list above.
- The choice is kept for you, per view, and shows at once in your other windows. The trash
  always shows the default columns.
- On wide screens the asset tag stays in place at the start of the row while you scroll
  sideways, and so does the state at the end while it is the last column.
- Drag a column's edge, or focus it and use the arrow keys, to make it wider or narrower. The
  widths are kept for you, per view. **Reset widths** puts them back.

## Picking an asset on a record

- The asset picker on incidents and service requests finds an asset by part of its name, tag,
  barcode, serial number or the serial discovery found. The API behind it can also narrow to a
  product type (with the types below it) and a site, and page through long results; the forms'
  pickers gain those controls when the record screens adopt them.
- It only offers assets you are allowed to see; someone without asset access sees only the
  assets they hold.

## Linked records

- Once work items offer it, the asset page shows **Linked records**: per kind (incidents,
  service requests, problems, changes, releases), how many are still worked (open, paused, or
  resolved and not yet closed) and how many in all. Choose a kind to list them.
- The counters count only the records you are allowed to see (D-158), and list the same ones.
- Until work items offer the links, the panel does not show.

## Raising a work item from an asset

- On the asset page, **Raise an incident**, **Raise a service request** or **Raise a change**
  (in the actions, for those who may create them) asks for a template, or a catalogue item for a
  request. Only templates you may use are offered.
- The normal form then opens with the asset and the person who holds it filled in; everything
  stays editable. A change's form takes no asset yet, so only the person is filled in.
- Once work items report it, the asset's history shows "INC-n raised from this asset".

## Giving an asset to someone

- Giving an asset that is in stock to a person or a department moves it to the default in-use
  state; taking it back from them moves an in-use asset to the default in-stock state. The
  history shows the move as made by the system.
- An asset in repair, retired, disposed or out on a loan keeps its state, and so does any asset
  whose life cycle does not allow the move; the assignment still goes through.
- Admins can switch on the "An asset's state changed" notification (off by default) to tell the
  person holding an asset whenever its state changes.

## Changing many assets at once

- Pick rows (up to 1,000) and choose **Change selected**: edit a few shared fields (site,
  location, cost centre, GL code), change their state, assign them to a person or a department
  (or to no one), or move them to the trash.
- To act on more than the rows you can see, tick every row on the page. When more assets match
  the list, the bar says so and offers **Select all matching assets (N)**, where N is the list's
  own count for your search, view, product type and filters. Choose it, then **Change
  selected**: the change applies to every asset the list matches for you at the moment it
  starts (assets added later are not included). **Clear selection**, or another search, view
  or type, goes back to picking rows. Printing labels, merging, adding to a group and making
  assets loanable still work on the rows you ticked.
- One change takes at most 1,000 assets. When more match, the link shows the limit and is
  turned off, with the reason beside it: narrow the list with a search, a view or the type tree
  first. Nothing is cut short without telling you.
- The change runs in the background, as you. You can keep working; the dialog shows how far it
  got, then lists every asset it skipped and why (an asset at a site you do not manage, a move
  its life cycle does not allow, a change someone else made first). Nothing is changed silently.
- Costs and identifiers (tag, serial number, barcode) are changed one asset at a time.
- Moving to the trash never deletes: the assets can be restored from the trash.

## Merging duplicates

- Pick exactly two assets and choose **Merge**. The asset to keep comes first: the one
  discovery found, or the one scanned most recently. **Keep the other one** swaps them.
- For each field, choose whose value stays. Costs show only if you may see them.
- You need to manage both assets. Assets at two sites can be merged only by someone who
  manages both sites.
- After the merge, the duplicate is in the trash. Its tag, serial number and barcode still find
  the asset you kept, and opening the duplicate opens the asset you kept. Its linked records,
  costs, notes, fitted parts, groups and relationships move to the asset you kept.
- Its open loan and its bookings still to come move to the asset you kept too: the borrower now
  holds that asset, due back on the same date, and the bookings keep their dates and people.
  The duplicate is no longer held by anyone, even if you restore it later, and any question
  asking the borrower to acknowledge the duplicate is withdrawn.
  The merge window says what will move before you merge. Returned loans and past or cancelled
  bookings stay with the duplicate's history.
- The merge waits, and says why, when the asset you keep is on loan too (take one back first),
  when someone other than the borrower holds the asset you keep (take it back from them first),
  or when one of its bookings or its loan falls in the same time as a loan or booking that would
  move to it (change that booking first). Nothing is double-booked.
- Restoring the duplicate from the trash asks first: it comes back on its own, and what moved
  stays with the asset you kept.

## Importing from a file

- **Import** in the list's header takes a CSV (UTF-8) or Excel file of assets, consumables or
  vendors, up to 25 MB and 20,000 rows. The first row holds the column headings.
- Choose whether rows only add, only update, or both, and how an existing record is found
  (asset tag or serial number; a consumable by its product; a vendor by its name), then
  **Next**.
- **Match columns:** each column of your file is listed, in order, with its heading (or
  "Column 3" when the heading is blank) and a few of its values. Pick the field it fills (for
  assets also your asset custom fields), or **Don't import** to skip the column. Columns are
  matched by their position, so headings may be in any language, blank or repeated. Headings that already name a field (in English, Arabic or Urdu, or a custom field's
  name) are matched for you; check them. Fields marked **Required** need a column before you
  can go on: the record's key (asset tag or serial number, a consumable's product, a vendor's
  name) and, when rows may add records, an asset's name and product. A field can be matched
  to one column only; choosing it again moves it.
- Custom field values are read as the field expects: yes/no as Yes or No, a choice by its
  name in any language, several choices separated by `;`, dates as 2026-11-30.
- **Check the file** first: nothing changes. You see how many records would be added and
  updated and every row with a problem, named by your file's own column (its heading, or its
  position when the heading is blank); **Download
  the rows with problems** saves them as a file. **Import now** then applies the same file
  with the same matching.
- API: `POST /api/v1/assets/imports/preview` returns a file's headings, samples and a suggested
  mapping by position; `POST /api/v1/assets/imports?mapping=...` takes the mapping as a JSON
  array with one field per file column, in order (`""` = don't import, `custom.<key>` for a
  custom field), for example `["name","","product","custom.cost_centre"]`. It must have one
  entry per column of the file's first row, empty cells at its end included (send `""` for
  each; the preview's headings show how many there are). Without it the headings must be the standard ones (Name,
  Product, Asset tag, Serial number, Barcode, Site, Location, Vendor, Acquired on, Warranty
  expires on, Expires on, Description, Cost centre, GL code, Purchase price, Purchase tax,
  Currency).

## Exporting the list

- **Export** saves the list as you see it (the type tree node, your search, a saved view) as an
  Excel or CSV file; it is prepared in the background and appears under **My exports**.
- Costs (purchase price, tax, book value, total cost) are included only for people who may see
  asset costs. A built-in view other than All assets cannot be exported; the button says so.
- The file also holds the assets' custom fields in use, after the standard columns, with their
  names as headers in your language. Pick-list and multiple-choice values show their names,
  yes/no shows Yes or No and a person shows their name. Fields marked sensitive are left out.
- A file holds at most 40 columns. When there are more custom fields than fit, the export
  dialog names the ones left out.
