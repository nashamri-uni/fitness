# FitPlanner demo walkthrough

[Back to the README](../README.md)

## Generate a local demo

Run these commands from `app/` with Django debug mode enabled.

```bash
uv run python manage.py migrate
uv run python manage.py seed_data
uv run python manage.py seed_demo
```

Sign in as `demo` with password `demo12345678`. The fictional profile is set to hypertrophy and a five-day weekly workout goal. The default scenario opens on a dashboard with **Start Workout** available.

Regenerate the verified demo before a rehearsal if you want the dates to move up to the current week.

```bash
uv run python manage.py seed_demo --reset
```

To rehearse **Continue Workout**, **Resume** and **Discard Workout**, use the recovery scenario.

```bash
uv run python manage.py seed_demo --reset --with-recovery
```

On a fresh database, `--with-recovery` also works on the first run. The command schedules against Django's configured timezone by default. You can use the presentation browser's timezone when seeding.

```bash
uv run python manage.py seed_demo --reset --timezone Asia/Riyadh
uv run python manage.py runserver
```

`--reset` restores the verified demo's profile and replaces its programs, sessions, records and goal history in one transaction. A permission-free Django group marks accounts created by the new generator. The previous stock fixture is eligible for replacement when its identity, original workout day and session counts match. The command rejects ambiguous ownership, elevated permissions, connected Google identities, missing active exercises and references from other users. Running the default command again preserves the current demo and skips regeneration.

## Verified dataset

The December 6, 2026 run in `Asia/Riyadh` produced **108 completed workouts** over **101 training days** from June 1 through December 5. It used **27 active catalog exercises**, **94 planned sets**, **1,457 logged sets** and **69 current personal bests**. Recorded workouts lasted 32–74 minutes. Seven training dates had two workouts.

| Program | Ordered workout days | Completed workouts |
| --- | --- | ---: |
| Push / Pull / Legs · Hypertrophy | Push, Pull, Legs | 32 |
| Upper / Lower · Strength | Upper Strength, Lower Strength | 45 |
| Cardio & Endurance · Cardio | Steady Bike, Treadmill & Row | 31 |

The schedule had eleven three-day weeks, twelve four-day weeks and four five-day weeks. These are the eight weeks shown in Overview.

| Week beginning | Completed workouts | Distinct training days |
| --- | ---: | ---: |
| October 12 | 6 | 5 |
| October 19 | 4 | 4 |
| October 26 | 3 | 3 |
| November 2 | 6 | 5 |
| November 9 | 4 | 4 |
| November 16 | 5 | 5 |
| November 23 | 3 | 3 |
| November 30 | 6 | 5 |

The latest week reached 5 of 5 training days. Both workouts on Monday, November 30 contribute to the six-workout total. The eight recent weeks use a five-day target, and earlier weeks retain a four-day goal in goal history. On an earlier weekday or before a scheduled session can finish, the current week contains only workouts that fit before the generation time.

### Performance examples

| Exercise and metric | First | Latest | Best |
| --- | ---: | ---: | ---: |
| Barbell Bench Press maximum weight | 55 kg | 70 kg | 70 kg |
| Barbell Bench Press estimated one-rep max | 64.17 kg | 81.67 kg | 84 kg |
| Back Squat maximum weight | 65 kg | 85 kg | 95 kg |
| Romanian Deadlift maximum weight | 65 kg | 87.5 kg | 100 kg |
| Pull-up added weight | 0 kg | 5 kg | 5 kg |
| Push-up maximum repetitions | 11 | 13 | 13 |
| Plank longest hold | 45 s | 65 s | 70 s |
| Stationary Bike total duration | 21 min | 28 min | 28 min |

Bench press moved from 70 kg on November 19 to 65 kg on November 23, stayed at 65 kg on November 30, and returned to 70 kg on December 5. The bench press chart had 6, 18, 37 and 38 observations for the 1-month, 3-month, 6-month and all-time ranges. Muscle distribution covered all 12 catalog muscle groups, from 263 sets in the last month to 1,457 sets across the full history.

The fixture logs dumbbell loads per hand and pull-up weight as added load. Farmer's Walk uses controlled steps in the existing reps field, as described in the plan notes. To demonstrate estimated one-rep max, select a lift such as bench press. The timed and cardio exercises use the app's duration field.

## Feature coverage checklist

The checks below ran against an isolated copy of the app and database. Browser checks used the actual Django pages in Chrome. Counts refer to the seeded dataset before exercise of the edit and delete controls.

| Feature | Required and generated data | Expected behavior | Verified result |
| --- | --- | --- | --- |
| Overview totals and comparison | Current and previous weeks of completed, dated sessions | Show the current week's workout count and duration beside the same time last week | Chrome showed six workouts and 313 minutes, an increase of three workouts and 156 minutes over the same time the prior week. |
| Overview streak and recent activity | At least one completed workout in all 27 weeks, with source workout and records | Show the streak, personal-best count and latest workout's duration, exercises and completed set count | Chrome showed the 27-week streak, 69 personal bests and the latest Upper Strength workout with its session facts. |
| Daily and weekly charts | Eight weeks with rest days and seven dates with paired workouts | Daily mode shows individual dates. Weekly mode counts workouts separately from distinct training days | Switched Daily, the week selector and Weekly in Chrome. Checked the eight-row chart table and the six-workout, five-day example. |
| Weekly goal | Five-day profile target and dated four-day and five-day goals | Goal progress uses distinct local days. Day indicators follow the current week | Chrome showed 5 of 5 and 100%, with training and rest days. A regression test on Thursday verified upcoming days and 60% for three training days and four workouts. |
| Workout programs and builder | Seven ordered workout days with catalog images and 94 targets | Show three programs, ordered exercises, varied rests and targets, and normal, warm-up, drop and to-failure sets | Viewed all three programs in Chrome and opened the Push builder. Verified the warm-up control and checked all set types, orders, durations and thumbnails in tests. |
| Progress metrics | Repeated weighted lifts, rep-based sets, cardio intervals and timed holds | Show maximum weight, reps and estimated one-rep max for qualifying lifts, duration for cardio and longest hold for timed exercises | Selected bench press, stationary bike, plank, push-up and pull-up in Chrome. Checked nonempty observations and the metric appropriate to each catalog exercise. |
| Progress comparisons and ranges | About six months of dated logs with lighter weeks and plateaus | Show starting, latest and best values, both changes, chart data and links to source workouts for the selected range | Applied all four ranges, searched the exercise picker, checked percentages and followed a chart-table workout link in Chrome. |
| Muscle distribution | Actual completed sets with existing primary muscle links | Recalculate the muscle breakdown when the range changes | Applied the all-time and one-month filters in Chrome. Tests verified 12 groups and a total distribution near 100% after rounding. |
| Personal records | 69 bests derived from actual sets for 27 exercises | Show recent bests, filters, linked source workouts and eight exercises per page | Opened page two, searched for bench press, and combined the Chest and Max weight filters. The 70 kg result linked to a completed workout. Tests verified record sources, timestamps and flags. |
| Workout history | 108 completed workouts spread across several months, with notes and ratings | Populate the list, pagination, date filters, calendar and workout details | Opened page two, filtered by date and selected a two-workout date in the calendar. Opened a completed workout and checked its notes and exercise log. Tests verified ratings and timestamp consistency. |
| History actions | A completed Upper Strength workout with real set rows and saved targets | Edit notes, save a new training day, repeat a workout and delete a completed workout | Submitted all four actions through the Chrome forms. Opened the saved day in the builder and confirmed the deleted workout was inaccessible. |
| Start and continue | Default demo with no unfinished workouts and seven available plans | Start a workout, log a set and return to it via Continue Workout | Started Push from Overview, logged a set, returned via Continue Workout and discarded the temporary session in Chrome. |
| Session recovery | One current Push workout with three logged sets and an older Treadmill & Row workout with one logged interval | Show logged and remaining sets. Resuming the older session saves the current one in recovery | Opened the active progress view and recovery list in Chrome, resumed and discarded the older workout, and resumed Push. Tests confirmed the unfinished interval cannot replace a completed-workout best in analytics. |
| Safe regeneration | Verified demo marker, legacy stock fixture and separate users' data | Replace only demo data, prevent duplicates, and roll back on errors | Tested the legacy reset against the previous command's output. Regression tests checked repeat runs, real-user isolation, cross-account references, missing exercises and rollback after a seeded failure. |

### Independent application checks

| Feature | Verified result |
| --- | --- |
| Registration and password authentication | Registered a separate test account in Chrome. Signed in to the demo with its username and again with its email. |
| Google OAuth | Ran the existing Google integration tests with provider responses mocked. Confirmed password login works when the Google client is unconfigured. A live Google sign-in requires a configured client. |
| English, Arabic and appearance | Switched between English and Arabic in Chrome, checked right-to-left layout in Arabic, and checked that dark mode persisted across the language change. Captured both the light English and dark Arabic dashboards. |
| Exercise library management | The demo account was redirected to the library on attempting to open management. The existing exercise tests passed administrator creation and editing, filters, local images and Arabic exercise names. |

### Automated checks

| Command | Result |
| --- | --- |
| `uv run python manage.py check` | Passed with zero issues |
| `uv run python manage.py makemigrations --check --dry-run` | Zero model changes detected |
| `uv run python manage.py test` | 169 passed, including 12 demo regression tests |
