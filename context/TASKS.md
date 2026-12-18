# Household Pantry App — Task Checklist

Requirements and decisions: [CONTEXT.md](CONTEXT.md).

Check a box only when the task is implemented and verified. Planning documents do not count as implemented features. Pantry inventory, saved recipes, and manual weekly meal planning are implemented. AI and physical hardware verification remain pending. Printing/scanning hardware checks are deferred at the user’s request.

## Phase 1 — Foundation

- [x] Initialize the Django project and application structure.
- [x] Add dependency management and reproducible installation instructions.
- [x] Configure PostgreSQL using environment variables and provide an example environment file without secrets.
- [x] Add a Dockerfile and development Docker Compose setup with an isolated PostgreSQL database.
- [x] Create the base layout, navigation, and responsive styling for pantry, checkout, recipes, and meal planning.
- [x] Implement household access using the shared-login planning default (preference can be changed later).
- [x] Document local startup and database migration commands.

## Phase 2 — Item types and pantry inventory

- [x] Create ItemType and PantryItem models and migrations with foreign-key protection and unique serial numbers.
- [x] Support creating, listing, and editing item types, including varieties.
- [x] Validate item-type names and handle duplicate names consistently.
- [x] Add individual packages with an item type and optional expiration date.
- [x] Add multiple packages in one operation, each with its own serial number.
- [x] Show available pantry items with item type, serial number, and expiration date.
- [x] Add search and expiration-date sorting, handling unknown dates clearly.
- [x] Allow correction of an item's type or expiration date while keeping its serial number unchanged.
- [x] Register inventory models in Django admin for maintenance.
- [x] Verify unique serials, foreign-key integrity, bulk entry, and unknown expiration dates.

## Phase 3 — Labels, checkout, and undo

- [x] Generate a 4×6 label image with item name, readable serial, barcode, and expiration date when known.
- [x] Add a browser print view and a label reprint action.
- [x] Implement a dedicated scan checkout screen with keyboard input, manual submission, and clear feedback.
- [x] Create the inventory-event model and migration for checkout and restore history.
- [x] Implement atomic checkout that preserves the item and records its history.
- [x] Handle unknown serials and already checked-out items without changing inventory.
- [x] Keep scan input ready for successive scans after submission.
- [x] Add checkout history and an undo action that restores availability and records the event.
- [x] Verify checkout/undo transitions, duplicate scans, and concurrent checkout requests.
- [ ] Verify printed label size and barcode readability on the actual printer and scanner.

## Phase 4 — Saved recipes

- [x] Create Recipe and RecipeIngredient models and migrations.
- [x] Support creating, viewing, editing, and deleting saved recipes.
- [x] Link required ingredients to item types and support optional ingredient amount text.
- [x] Allow creating a missing item type while entering a recipe.
- [x] Show available and missing ingredient types using active pantry items.
- [x] Explain in the interface that ingredient presence does not guarantee sufficient amount.
- [x] Verify availability matching across varieties, multiple packages, checkout, and restore.

## Phase 5 — Manual meal planning

- [x] Create the MealPlanEntry model and migration.
- [x] Add a weekly view with dates and meal slots.
- [x] Allow adding, moving, and removing saved recipes in the plan.
- [x] Show ingredient availability for planned recipes.
- [x] Provide a consolidated list of missing ingredient types for the selected plan period.
- [x] Verify that planning a meal leaves pantry inventory unchanged.

## Phase 6 — Production deployment and initial release

- [x] Add production Docker Compose configuration and a production application server.
- [x] Support connecting to the household's existing PostgreSQL server or an optional database container.
- [x] Configure production secrets, allowed hosts, debug settings, and static-file delivery.
- [x] Document home-network access, login setup, and any reverse-proxy configuration.
- [x] Configure persistent database storage when running PostgreSQL in Docker.
- [x] Document deployment, migrations, updates, and troubleshooting.
- [x] Document database backup and restore, and verify a restore using a disposable database.
- [x] Verify data persists across container recreation.
- [ ] Complete an end-to-end check: create a type, add packages, print labels, scan checkout, undo, save a recipe, and plan a meal.

## Phase 7 — Future AI features (deferred)

- [ ] Choose a local or hosted AI provider and document configuration and inventory data sent to it.
- [ ] Add an AI integration boundary separate from inventory and recipe business rules.
- [ ] Generate recipe suggestions from available item types.
- [ ] Generate meal-plan suggestions using saved recipes and/or suggested recipes.
- [ ] Let users review, edit, and explicitly save suggested recipes and plans.
- [ ] Validate generated ingredient references and show missing ingredients.
- [ ] Handle provider failures and invalid responses without changing existing inventory, recipes, or plans.
- [ ] Verify AI workflows preserve manual functionality and never check out pantry items automatically.

## Verification record — 2026-10-17

- 20 automated tests passed against PostgreSQL 17 in Docker, including simultaneous checkout requests, stale undo, rollback, uniqueness, CSRF, authentication, and label generation.
- Local SQLite suite passed 19 tests; the PostgreSQL-only concurrency test is skipped there.
- Browser checks covered login, creating an item type, adding two packages, label display, checkout by button, duplicate-scan feedback, and undo.
- Production image built and ran with Gunicorn, debug disabled, and fingerprinted static files served by WhiteNoise.
- Backup restored two test packages into a disposable database; recreating the PostgreSQL container retained both packages.
- Actual label printing, scanner compatibility, and Enter-suffix behavior still require hardware verification.
- Temporary browser test records and account were removed after verification.

## Phases 4 and 5 — 2026-10-17

- Saved recipe creation, editing, detail pages, deletion confirmation, and name search are implemented.
- Ingredient rows support existing item types, inline creation/reuse of varieties, optional amount notes, adding rows, and removal on save. Invalid or duplicate ingredients do not partially save a recipe.
- Recipe presence checks use exact item types and currently available packages; duplicate packages do not imply measured quantities.
- The Monday–Sunday planner supports breakfast, lunch, and dinner with multiple recipes per slot, week navigation, adding, moving, and removing meals.
- Missing ingredient types are combined across the selected week and show which recipes need them.
- Scheduled recipes cannot be deleted until their planned meals are removed. Planning and recipe changes never check out inventory.
- 37 automated tests passed against PostgreSQL, including recipe transaction rollback, ingredient matching after checkout/undo, weekly boundaries, combined missing ingredients, and unchanged pantry data during plan changes.
- Browser checks covered inline variety creation, dynamically adding an ingredient row, saving a recipe, scheduling it, moving it to another date/slot, and removal confirmation.
- The additive migration was applied to the local Docker database after creating a backup. The production app was rebuilt with the new pages.
- Physical printing/scanning verification remains deferred. The complete phase 6 end-to-end task remains open until that hardware portion is verified.

## My Pantry enhancements — 2026-10-17

- [x] Rename website branding, browser titles, login welcome, admin header, and label heading to My Pantry.
- [x] Add an accessible dark-mode toggle available before and after login.
- [x] Follow system appearance initially and persist an explicit light/dark choice per browser, with a fallback when browser storage is unavailable.
- [x] Keep printable barcode images black on white in either theme.
- [x] Add multi-item shopping-trip entry with existing or inline-created varieties, individual package counts, and optional expiration dates.
- [x] Save each trip atomically, retaining a record linked to every created package.
- [x] Protect shopping-trip submissions against duplicate retries, including concurrent requests.
- [x] Print a trip's labels together and reopen historical trips for bulk reprinting.
- [x] Include single-type additions in shopping-trip history while retaining the quick entry screen.
- [x] Verify trip validation, rollback, duplicate protection, date handling, label selection, and history against PostgreSQL; all 48 tests pass.
- [ ] Visually verify dark/light modes and the shopping-trip editor in a browser. Browser automation was blocked by the browser tool's URL policy during this change.

The migration adds shopping-trip records and a nullable link on existing pantry items. Existing items keep their serials and inventory state. A backup was taken before migration, and the running Docker app was rebuilt and updated. Physical printing/scanning verification remains deferred.

## Checkout without labels — 2026-10-17

- [x] Add manual checkout by item type to the Checkout page, with available package counts.
- [x] Select the earliest known expiration date first; use unknown dates last and oldest creation time to break ties.
- [x] Preserve serial scanning and reuse checkout history and undo for manually selected packages.
- [x] Protect manual checkout retries against removing another package, including after undo or when the last package was consumed.
- [x] Verify ordering, exact variety matching, out-of-stock handling, rollback, request validation, and concurrent manual/serial checkout behavior.
- [x] Update the running Docker app and document the workflow.

All 62 automated tests passed against PostgreSQL, including three new concurrent checkout scenarios. The additive migration only adds nullable request IDs to history; a backup was taken before applying it. Physical printing/scanning verification remains deferred. Visual browser checks remain pending because of the previously reported browser URL-policy restriction.

## Source readability — 2026-10-21

- [x] Document every Python function and class, including form validation, model behavior, services, views, test helpers, and migration roles.
- [x] Explain transaction boundaries, locking, duplicate request handling, stale undo protection, and presence-based recipe matching.
- [x] Comment frontend event handlers, theme persistence, Django formset row cloning, template inputs, CSS sections, and Docker/settings responsibilities.
- [x] Compare all 58 reviewed code/config/template files with their prior versions, excluding comments/docstrings, to confirm executable content is unchanged.
- [x] Verify all 190 Python functions/classes have docstrings and run the existing test suites and JavaScript syntax checks.

All 62 tests passed against PostgreSQL. Local SQLite checks passed 57 tests with five PostgreSQL-only concurrency tests skipped. Changes are documentation-only; no schema update or production restart is required.
