# My Pantry — Project Context

Last updated: 2026-10-21

## Purpose

Build a web app for one household to track physical food packages and plan meals based on available pantry items. Run the production app on a home server in Docker containers, accessible only on the home network.

This document records requirements and design decisions. See [TASKS.md](TASKS.md) for implementation progress. The Django foundation, pantry inventory, labels, checkout/undo, saved recipes, and manual weekly meal planning are implemented. AI remains planned. Physical printing/scanning checks are deferred at the user’s request. See the checklist for verification details.

## Agreed technology

- Python and Django for the application.
- PostgreSQL for persistent data.
- Docker Compose for development and production deployment.
- Django templates with limited JavaScript are the initial frontend approach.
- Provide configuration for an existing PostgreSQL server or a PostgreSQL container. Use an isolated development/test database rather than production data.

## Inventory requirements

- Track each physical package individually: two bags of rice produce two pantry records and two serial numbers.
- Do not track weights, volumes, remaining portions, or partial usage.
- Each pantry item references a reusable item type and has a unique, immutable serial number.
- Each pantry item has an optional expiration date. An unknown date is valid and must display clearly.
- Users can create and edit item types, including varieties such as white rice and brown rice. Brand tracking is outside the initial scope.
- Support adding multiple packages of the same type in one operation, generating a distinct serial number for each.
- A partly used package stays available until the household scans it out.
- Preserve checked-out records and checkout history. Users can undo checkout and restore availability.
- Referenced item types must not be deleted in a way that breaks pantry records or recipes.

## Labels and scanning

- The printer appears as a standard 4×6 printer.
- The backend generates a printable label image. The browser handles printing.
- Initial label content: item-type name, human-readable serial number, barcode encoding that serial, and expiration date when known.
- Support reprinting an existing label without changing its serial number.
- The scanner acts as a keyboard. Provide a dedicated checkout screen with an obvious scan input and clear success/error feedback.
- Confirm the barcode symbology against the scanner during implementation. Code 128 is a proposed default, subject to hardware verification.
- Confirm whether the scanner appends Enter; provide manual submission as a fallback.
- Repeated scans of an already checked-out item must not affect any other package or create duplicate checkout events.
- Checkout and undo must be atomic so simultaneous requests cannot corrupt inventory or history.
- Actual label sizing, barcode readability, and scanner behavior require a physical hardware check.

## Recipes and meal planning

- Users manually create, edit, and save recipes with instructions and required ingredients.
- Recipe ingredients reference item types so availability can be matched to inventory.
- Recipes may store ingredient amounts as instructions; inventory does not measure whether those amounts are available.
- Show which required ingredient types are available and which are missing.
- Presence means at least one active package exists; it does not guarantee sufficient contents or servings.
- Support a manual meal plan assigning saved recipes to dates and meal slots.
- Planning or cooking a recipe does not automatically check out packages.
- The weekly plan includes a consolidated missing-ingredient view, grouped by item type with the recipes that need it. A full shopping-list workflow can be added later.

## Future AI integration

AI is a later phase, not a requirement for the initial release. Allow future integration to suggest recipes and meal plans using available inventory and to save suggestions after user review. Keep integration code separate from inventory and recipe rules. AI suggestions must not directly check out items or silently overwrite saved content. Provider selection, credentials, and hosted versus local models remain undecided.

## Proposed data model

Use one PostgreSQL database with linked tables, not two independent databases. The two core inventory tables are supplemented by recipe, planning, and history tables.

| Entity | Main fields and relationships |
| --- | --- |
| ItemType | ID, name, timestamps; shared catalog of ingredient varieties |
| PantryItem | ID, unique serial number, item-type foreign key, nullable expiration date, created timestamp, checkout state/timestamp |
| InventoryEvent | Pantry-item foreign key, action (checkout or restore), timestamp; retained audit history |
| Recipe | ID, name, instructions, timestamps |
| RecipeIngredient | Recipe foreign key, item-type foreign key; optional amount text |
| MealPlanEntry | Date, meal slot, recipe foreign key |

Exact field names and constraints will be finalized in Django migrations. Serial uniqueness and foreign-key integrity must be enforced in the database. Checkout state and history must be updated in the same transaction.

## Deployment and access

- Production runs on the home server and is restricted to the home network.
- A shared household login is implemented using Django authentication, following the planning default. There are no built-in credentials; create the household account with createsuperuser. The user can choose another access model later.
- Use production settings with debug disabled and environment-based configuration for secrets, database access, and allowed hosts.
- Preserve PostgreSQL data across container replacement. Document database backup and restore procedures.
- Document initial setup, migrations, static assets, updates, and basic troubleshooting.
- Remote access, public hosting, native mobile apps, and multi-household accounts are outside the initial scope.

## Decisions to verify during implementation

These do not block project setup:

- Shared household login versus another access model.
- Label layout, image resolution, printer scaling, and supported barcode symbology.
- Scanner Enter suffix and preferred scan feedback.
- The implemented planner uses breakfast, lunch, and dinner and supports multiple recipes in the same slot.
- Home-server database connection and any existing reverse proxy.

## Completion expectations

A feature is complete when its behavior is implemented, its relevant checks pass, and any needed setup instructions are updated. Automated checks should focus on inventory integrity, checkout/undo, ingredient matching, and core workflows. Hardware-dependent checks must remain open until verified with the real printer/scanner.

## Recipe and planning implementation notes

- Recipe ingredients reference exact varieties, rather than matching generic names or substituting varieties automatically.
- A recipe must have at least one ingredient through the household editor. Each item type is listed once; optional amounts are free-text recipe notes.
- New item types are created when the recipe is saved. Existing names are reused case-insensitively; failed recipe saves roll back new types and ingredient changes together.
- The meal planner shows Monday–Sunday weeks and uses the household timezone. Users can move meals by editing their date or slot.
- Deleting a recipe with planned meals is blocked; remove its meal entries first. Removing a planned meal preserves its saved recipe.
- Availability is recalculated from active pantry packages when pages load. There is no package reservation, amount allocation, or automatic checkout.

## Appearance and shopping-trip additions

- The website is named **My Pantry**. Python package names, database names, and Docker project names remain unchanged.
- A light/dark appearance toggle is available on the login screen and throughout the app. It initially follows the device preference, then remembers an explicit choice in the current browser. No account/database theme setting is needed.
- A shopping trip accepts multiple item varieties before saving. Each row can select an existing variety or create a new one, has an optional expiration date, and specifies how many individual packages to create. Different dates for one variety use separate rows.
- Saving is atomic: the trip, new varieties, and all packages commit together. A unique submission ID prevents a retried or double-submitted trip from creating duplicate packages.
- Shopping trips are retained with their creation time and an optional name. Each package has a nullable reference to its trip; items created before this feature remain valid without one.
- The shopping-trip history reopens all labels for a trip in one browser print job. Reprinting never creates inventory or changes serials. Historical labels include the trip's packages even if some have since been checked out.
- Each trip supports up to 50 rows and 200 packages; each row supports 1–100 packages. Counts control creation of separate physical-package records, not remaining contents.
- The original single-variety entry screen remains available and now also records an addition transaction.
- Label images stay black on white and are independent of appearance mode. Physical printer/scanner checks remain deferred.

## Checkout by item type

- The Checkout page supports serial scanning and manual item-type selection side by side. The type selector shows only in-stock varieties with active package counts.
- Manual checkout removes one available package of the exact selected variety. Priority is earliest known expiration date (including overdue packages), then unknown dates. Equal expiration dates are ordered by oldest creation time and then package ID.
- Manual checkout uses the same inventory state and checkout/restore events as serial checkout, so the existing History undo action restores the exact selected record.
- A unique nullable request ID on checkout events prevents a repeated manual submission from removing another package. Existing events and serial checkout keep null request IDs; existing inventory is unchanged by this migration.
- Selection, state changes, and event creation are atomic. Type and package locks protect concurrent requests, including competing serial scans. Different fresh submissions may each remove one package when stock remains.
- Physical labels remain optional. Internal serial numbers are still assigned for record identity and history.

## Source documentation

As of 2026-10-21, application functions/classes and tests have explanatory docstrings. Inline comments describe the non-obvious transaction, locking, formset, template, theme, printing, and deployment contracts. Historical migration operations remain unchanged. Keep this documentation aligned with future behavior changes, especially checkout priority, duplicate-submission protection, and availability matching.
