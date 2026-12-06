<div align="center">
  <p>
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="assets/readme/hero-dark.png">
      <source media="(prefers-color-scheme: light)" srcset="assets/readme/hero-light.png">
      <img src="assets/readme/hero-light.png" alt="FitPlanner. Plan. Train. Track. Improve. A preview of the dashboard and active session." width="1600">
    </picture>
  </p>

  <p>
    <a href="#technology-stack"><img src="https://img.shields.io/badge/Python-3.12%2B-2563eb?style=flat-square&amp;labelColor=151e2e&amp;logo=python&amp;logoColor=white" alt="Python 3.12 or later"></a>
    <a href="#technology-stack"><img src="https://img.shields.io/badge/Django-MVT-2563eb?style=flat-square&amp;labelColor=151e2e&amp;logo=django&amp;logoColor=white" alt="Django MVT"></a>
    <a href="#technology-stack"><img src="https://img.shields.io/badge/SQLite-database-2563eb?style=flat-square&amp;labelColor=151e2e&amp;logo=sqlite&amp;logoColor=white" alt="SQLite database"></a>
    <a href="#technology-stack"><img src="https://img.shields.io/badge/JavaScript-vanilla-2563eb?style=flat-square&amp;labelColor=151e2e&amp;logo=javascript&amp;logoColor=white" alt="Vanilla JavaScript"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/nashamri-uni/fitness?style=flat-square&labelColor=151e2e&color=2563eb" alt="License"></a>
  </p>
  <p>
    <a href="#features"><img src="https://img.shields.io/badge/Language-English%20%2F%20Arabic-2563eb?style=flat-square&amp;labelColor=151e2e" alt="English and Arabic"></a>
    <a href="#screenshots"><img src="https://img.shields.io/badge/Theme-Light%20%2F%20Dark-2563eb?style=flat-square&amp;labelColor=151e2e" alt="Light and dark modes"></a>
    <a href="https://github.com/nashamri-uni/fitness/issues"><img src="https://img.shields.io/github/issues/nashamri-uni/fitness?style=flat-square&amp;label=Issues&amp;labelColor=151e2e&amp;color=2563eb&amp;logo=github&amp;logoColor=white" alt="Open GitHub issues"></a>
    <a href="https://github.com/nashamri-uni/fitness"><img src="https://img.shields.io/github/stars/nashamri-uni/fitness?style=flat-square&amp;label=Stars&amp;labelColor=151e2e&amp;color=2563eb&amp;logo=github&amp;logoColor=white" alt="GitHub stars"></a>
  </p>
  <p>
    <a href="#quick-start"><strong>Quick Start</strong></a> ·
    <a href="#features">Features</a> ·
    <a href="#screenshots">Screenshots</a> ·
    <a href="#documentation">Documentation</a>
  </p>
</div>

## About FitPlanner

FitPlanner is a browser-based workout planner and training log for strength and cardio. Build reusable programs from the exercise library, log your sets as you train, and see how your performance changes over time.

## Table of Contents

[About FitPlanner](#about-fitplanner) · [Features](#features) · [Screenshots](#screenshots) · [Technology Stack](#technology-stack) · [Quick Start](#quick-start)

[Authentication](#authentication) · [System Architecture](#system-architecture) · [Project Structure](#project-structure) · [Testing](#testing) · [Contributors](#contributors) · [Documentation](#documentation) · [License](#license)

## Features

| Area | What you can do |
| --- | --- |
| **Workout Planning** | Build programs with named, ordered workout days. Set exercise targets for sets, reps, weight, duration and rest. |
| **Exercise Library** | Search the catalog and filter by muscle group, equipment, type or difficulty. Open an exercise for its instructions and available media. Administrators can manage catalog entries. |
| **Training Sessions** | Start a workout from a plan, log sets and use rest timers. Finish with an optional rating and notes. Use the history list or calendar to review, edit or repeat completed workouts. |
| **Analytics and Progress** | Review daily and weekly training activity, weekly goals and streaks. Filter exercise performance trends and see how completed sets are distributed by primary muscle group. |
| **Personal Records** | Track personal bests for weight, reps, set volume and duration. Browse records by exercise, muscle group or record type. |
| **Authentication** | Register an account, sign in with a username or email, and manage your profile. Google sign-in is available when configured. |
| **Language and Appearance** | Switch between English and Arabic with right-to-left layout. Choose light or dark mode on desktop or mobile. |

## Screenshots

These screens use sample training data. Select any image to open it at full resolution.

### Dashboard

[![FitPlanner dashboard with weekly activity, training goals and recent workouts](assets/readme/dashboard.png)](assets/readme/dashboard.png)

<details>
<summary>Exercise Library, Workout Programs and Workout Builder</summary>

### Exercise Library

[![Exercise cards with media, muscle groups and equipment filters](assets/readme/exercise-library.png)](assets/readme/exercise-library.png)

### Workout Programs

[![Workout programs with named training days and start buttons](assets/readme/workout-programs.png)](assets/readme/workout-programs.png)

### Workout Builder

[![Program builder with day tabs, set targets and an exercise picker](assets/readme/workout-builder.png)](assets/readme/workout-builder.png)

</details>

<details>
<summary>Active Training Session and Workout History</summary>

### Active Training Session

[![Active workout showing set targets, logged sets and progress](assets/readme/training-session.png)](assets/readme/training-session.png)

### Workout History

[![Workout history with completed sessions, filters and a calendar view option](assets/readme/workout-history.png)](assets/readme/workout-history.png)

</details>

<details>
<summary>Login Page and Dark Mode</summary>

### Login Page

[![FitPlanner login page with empty email or username and password fields](assets/readme/login.png)](assets/readme/login.png)

### Dark Mode

[![FitPlanner dashboard in dark mode with the Arabic right-to-left layout](assets/readme/dark-mode.png)](assets/readme/dark-mode.png)

</details>

## Technology Stack

- **Backend** — Python 3.12+ and Django's Model–View–Template (MVT) architecture.
- **Database** — SQLite via the Django ORM.
- **Frontend** — Django templates, CSS, vanilla JavaScript and Chart.js loaded from a CDN.
- **Authentication** — Django auth with a custom user model and django-allauth for optional Google OAuth.

## Quick Start

Install [uv](https://docs.astral.sh/uv/getting-started/installation/). It can download Python 3.12 and create the virtual environment on Windows, macOS and Linux.

```bash
git clone https://github.com/nashamri-uni/fitness.git
cd fitness/app
uv sync --locked --python 3.12
uv run python manage.py migrate
uv run python manage.py seed_data
uv run python manage.py runserver
```

Open [FitPlanner locally](http://127.0.0.1:8000/) and register an account. The exercise seed uses the media included in the repository.

For an optional local demo, run `uv run python manage.py seed_demo` from `app/` after seeding the exercise catalog. Sign in with username `demo` and password `demo12345678` to browse three programs and about six months of training history. The account is ready to start a workout.

Use `uv run python manage.py seed_demo --reset` to regenerate a verified demo account. Add `--with-recovery` to that command to include a partially logged workout and an older unfinished workout. The command requires Django debug mode. See the [demo walkthrough](docs/demo-data.md) for the timezone option and a feature checklist.

To access [Django admin](http://127.0.0.1:8000/admin/), create an administrator with `uv run python manage.py createsuperuser` from `app/`. For deployment, use the [production settings](docs/authentication.md#deployment-settings).

<details>
<summary>Local setup troubleshooting</summary>

- Reopen your terminal after installing uv, then run `uv --version`.
- Run the management commands from `fitness/app` so uv can find the project environment.
- If port 8000 is in use, run `uv run python manage.py runserver 8001` and open port 8001 in your browser.
- If the exercise library is empty, run `uv run python manage.py seed_data`.
- If Chart.js is unavailable, use the dashboard's chart data table.

</details>

## Authentication

Register at `/accounts/register/` with a unique username, an available email address and a password. Sign in at `/accounts/login/` with your username or email. People with blank or shared legacy email addresses can sign in with an unambiguous username.

To enable **Continue with Google**, configure a Google OAuth web client and set `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` in `app/.env`. See the [authentication guide](docs/authentication.md#google-sign-in-for-local-development) for the callback URL, account connection, legacy email migration and deployment settings.

## System Architecture

[![Browser requests reach Django views via URL routing. Views render templates and use services and models backed by SQLite.](assets/readme/architecture.svg)](assets/readme/architecture.svg)

Views use forms to validate input, services for training and analytics logic, and the Django ORM for data access. Templates render localized pages, and browser-side JavaScript powers the workout builder, active sessions and charts.

## Project Structure

```text
fitness/
├── app/
│   ├── config/         Django settings and root URL routing
│   ├── accounts/       Registration, authentication and profiles
│   ├── exercises/      Exercise library, administration and seed data
│   ├── plans/          Programs, workout days and the builder
│   ├── workouts/       Active sessions, history and personal records
│   ├── analytics/      Dashboard, exercise progress and training metrics
│   ├── templates/      Django templates and shared partials
│   ├── static/         CSS, JavaScript, fonts and exercise media
│   ├── locale/ar/      Arabic translations
│   └── manage.py
├── assets/readme/      Banners, screenshots and architecture diagram
├── docs/               Authentication, deployment and demo guides
└── AGENTS.md           Project and contributor conventions
```

## Testing

From `app/`, run the Django test suite.

```bash
uv run python manage.py test
```

All **169 tests passed** with Python 3.12 and the locked dependencies on December 6, 2026. The suite covers account flows, ownership, exercise filtering, program editing, session logging and history, records, analytics, Arabic localization and safe demo regeneration.

## Contributors

[![FitPlanner contributor avatars](https://contrib.rocks/image?repo=nashamri-uni/fitness)](https://github.com/nashamri-uni/fitness/graphs/contributors)

[View all contributors on GitHub](https://github.com/nashamri-uni/fitness/graphs/contributors)

## Documentation

- [Authentication and deployment](docs/authentication.md) covers Google OAuth, SMTP, legacy email migration and production configuration.
- [Demo walkthrough](docs/demo-data.md) covers generation, reset, recovery and the verified presentation scenarios.
- [Project conventions](AGENTS.md) covers the domain model, route map and development workflow.
- [Root URL configuration](app/config/urls.py) shows the entry points for each Django app.

<details>
<summary>Rebuild the Arabic translation catalog</summary>

The repository includes the compiled Arabic catalog. If you edit UI strings, install GNU gettext and run these commands from `app/`.

```bash
uv run python manage.py makemessages -l ar
uv run python manage.py compilemessages
```

</details>

## License

FitPlanner's original source code is licensed under the GNU General Public License v3.0 (GPLv3).

See the [LICENSE](LICENSE) file for details.

Third-party assets remain subject to their respective licenses.
