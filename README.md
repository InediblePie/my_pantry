# My Pantry

A Django app for tracking physical pantry packages, printing barcode labels, and checking packages out with a keyboard scanner. Includes a household login, user-managed item types, optional expiration dates, checkout history, and undo. Saved recipes and manual weekly meal planning match ingredients to available pantry item types. AI suggestions remain planned.

Requirements and progress live in [context/CONTEXT.md](context/CONTEXT.md) and [context/TASKS.md](context/TASKS.md).

## Start with Docker

Requires Docker with Compose v2.24.4 or newer. Prefix Docker commands with `sudo` if your server requires it.

1. Copy `.env.example` to `.env`. Replace the secret key and database password. Generate a secret with `python -c 'import secrets; print(secrets.token_urlsafe(50))'`.
2. Start an isolated PostgreSQL database and wait for it to be healthy:

   ```sh
   docker compose --profile database up -d --wait db
   docker compose build web
   docker compose run --rm web python manage.py migrate
   docker compose run --rm web python manage.py createsuperuser
   docker compose up -d web
   ```

3. Open [localhost:8000](http://localhost:8000) and sign in with the account you created. One shared household account is the implemented default. There are no built-in credentials.
4. Create an item type, add one or more packages, and print the generated labels. Use **Scan checkout** when a package is finished and **History** to undo mistakes.

The database service uses a named volume. Stopping containers retains inventory; `down --volumes` deletes it, so do not use that flag on household data.

## Existing PostgreSQL server

Set `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_DB`, `POSTGRES_USER`, and `POSTGRES_PASSWORD` in `.env` to an isolated database on your server. The database must exist and the account must own its schema or have migration privileges. Omit the `--profile database` database startup command. The web service has no dependency on the bundled database. Inside Docker, `localhost` means the web container; use the database server's reachable address.

## Local Python development

Python 3.14 and the DejaVu Sans font are used by the container. With another supported Python version, recreate the dependency lock before changing it.

```sh
python -m venv .venv
.venv/bin/pip install -r requirements.txt
```

Export the variables from `.env` in your shell before running Django. Local Python does not automatically load `.env`. For local PostgreSQL, set `POSTGRES_HOST` to the server address rather than `db`.

For a disposable preview without PostgreSQL:

```sh
DJANGO_DEBUG=true PANTRY_SQLITE=true .venv/bin/python manage.py migrate
DJANGO_DEBUG=true PANTRY_SQLITE=true .venv/bin/python manage.py createsuperuser
DJANGO_DEBUG=true PANTRY_SQLITE=true .venv/bin/python manage.py runserver
```

SQLite is an opt-in development convenience; PostgreSQL is the deployment default and is required to verify row locking.

## Verification

```sh
.venv/bin/python manage.py test --settings=config.test_settings
# With Docker and the development PostgreSQL database:
docker compose run --rm web python manage.py test --settings=config.postgres_test_settings
```

The PostgreSQL test account needs permission to create a test database. The bundled PostgreSQL account has this permission. Django creates and removes a separate test database. Never point tests at the production configuration.

## Appearance

Use **Dark mode** in the header to toggle appearance, including on the login screen. The initial theme follows your system preference. Your explicit choice is remembered in this browser and shared with other tabs. With browser storage disabled, the toggle still works for the current page. Labels always print black on white.

## Shopping trips and bulk labels

Choose **Add shopping trip** from the pantry or **Shopping trips** in the menu. Add a row for each variety and expiration date, selecting an existing item type or entering a new variety. Enter the number of physical packages in each row; each package gets its own serial and label. Unknown dates are allowed. Use **Add another item** for more rows and check **Delete** to skip one.

Nothing is added until **Save trip & prepare labels** is submitted. All rows save together, and repeating the same submission does not create duplicate packages. A trip supports up to 50 rows and 200 packages, with up to 100 packages per row.

The resulting page prints the whole trip in one job. Reopen it from **Shopping trips** to reprint later without creating new inventory. These historical labels still include packages that have since been checked out. **Add packages** remains a quick entry option for one variety and is also recorded in shopping-trip history. Older inventory remains valid and is not assigned an invented trip.

## Recipes and weekly meal planning

Open **Recipes** to create, edit, search, or delete saved recipes. Add instructions and at least one ingredient. In each ingredient row, select an existing item type or enter a new variety; new varieties are added to your catalog when you save. Use **Add another ingredient** for more rows and check **Delete** to remove a row on save. Amounts/notes are optional and do not change inventory tracking.

Recipe pages show present and missing ingredient types. Matching uses exact varieties: white rice does not automatically satisfy brown rice. At least one available package means a type is present; the app cannot determine whether there is enough for the recipe or for several meals.

Use **Plan this meal** from a recipe, or open **Meal plan** and choose a date and breakfast/lunch/dinner slot. The planner shows Monday–Sunday weeks and supports multiple recipes in one slot. Use **Edit / move** to change the recipe, date, or slot, and **Remove** to remove an entry after confirmation. The week's missing-ingredient list combines types across recipes. Planning does not reserve or check out packages.

Recipes used in a meal plan are protected from deletion. Remove their planned entries first. Removing a planned meal preserves its recipe and all pantry records.

Existing installations need the new migration after rebuilding:

```sh
docker compose -f compose.yaml -f compose.production.yaml build web
docker compose -f compose.yaml -f compose.production.yaml run --rm web python manage.py migrate
docker compose -f compose.yaml -f compose.production.yaml up -d web
```

## Labels and scanning

Labels are 812×1218 PNGs (4×6 inches at 203 dpi) with Code 128 barcodes. Select 4×6 paper, 100% scale, zero margins, and disable browser headers and footers. Each package has a separate label; use **Label** on the pantry list to reprint or download its image. Barcode modules are rendered without image resampling.

The scanner should type the serial number and optionally Enter. Otherwise, use the checkout button. The field is focused after each checkout. Only the scanned package is removed from available inventory; repeated scans do not remove another package. Undo applies only to the current checkout, protecting against old history pages. Actual printer/scanner compatibility must be confirmed with your hardware.

## Checkout without a label

Open **Checkout** and use **No label? Choose a type**. The dropdown shows only item types with available packages and includes their package counts. Submitting checks out exactly one package of that variety:

1. Earliest known expiration date first, including overdue dates.
2. Packages with unknown dates after all dated packages.
3. Oldest added package first when expiration dates tie (or all dates are unknown).

The success message identifies the chosen package and expiration date. It uses the same checkout history and undo action as scanning. Repeating the same form submission does not check out another package, even after undo. A fresh form submission represents a new checkout. Labels are optional for this workflow; packages retain internal serial numbers for history.

## Production on the home server

Set a strong secret and password, `DJANGO_DEBUG=false`, `BIND_ADDRESS` to the server's LAN IP, and `DJANGO_ALLOWED_HOSTS` to the hostnames/IPs used to access it (no schemes). Set `DJANGO_CSRF_TRUSTED_ORIGINS` if accessing through another trusted origin. Restrict access using the server firewall; the application cannot enforce your network perimeter. Do not forward its port from the internet.

Use the production override to remove the source mount and run Gunicorn with static assets served by WhiteNoise:

```sh
docker compose -f compose.yaml -f compose.production.yaml --profile database up -d --wait db
docker compose -f compose.yaml -f compose.production.yaml build web
docker compose -f compose.yaml -f compose.production.yaml run --rm web python manage.py migrate
docker compose -f compose.yaml -f compose.production.yaml run --rm web python manage.py createsuperuser
docker compose -f compose.yaml -f compose.production.yaml up -d web
```

Omit the database startup when using external PostgreSQL. Back up before updates, rebuild the image, run migrations, and recreate the web service. Run `docker compose logs web` to investigate errors. A missing secret prevents startup; database connection errors usually mean the database is not healthy yet or the host/credentials are incorrect.

If using a reverse proxy, forward to the loopback-bound web port. HTTPS deployment needs trusted proxy handling configured for your actual proxy topology before enabling `DJANGO_HTTPS=true`; the default is plain HTTP for the home network.

## Database backup and restore

For the bundled database, make a backup without stopping it:

```sh
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > pantry-backup.dump
```

To check restoration without touching live data, create a disposable database, restore into it, and inspect its records:

```sh
docker compose exec -T db sh -c 'createdb -U "$POSTGRES_USER" pantry_restore_check'
docker compose exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d pantry_restore_check --no-owner' < pantry-backup.dump
docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d pantry_restore_check -c "SELECT count(*) FROM pantry_pantryitem;"'
```

Use PostgreSQL's `pg_dump`/`pg_restore` tools with equivalent connection settings for an external database. Keep backups and `.env` separately in secure storage. A live-data recovery should be performed with the web service stopped, into a fresh database, before switching its configuration.
