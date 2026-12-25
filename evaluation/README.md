# Masar discovery experiment

The intended user is an AI student seeking a first role in Amman. The student wants to compare openings with employers worth contacting without misrepresenting an inquiry as an advertised role. All evaluation records are fictional.

## Reproduce from the repository root

After installing the development dependencies per the main README, run:

```sh
python -m evaluation.run
python -m pytest
```

The first command writes results.json. The second checks the saved results against a fresh run and exercises API behavior. Use an empty checkout to avoid touching personal data. No model, search service or mail credentials are needed.

## What runs

1. The discovery API reads SQLite state and checks the CV version for CV-only requests. A control-text filter screens discovery inputs.
2. When enabled, choose_tracks sends the target and location to the configured model with a JSON tool-selection prompt. The three tools find posted vacancies, specialist organizations and large employers. Invalid choices fall back to user-enabled tracks. The planner cannot select SMTP. The system prompts and executor are in masar_app/app.py.
3. The selected researchers use web search. A malformed array gets one format-repair request. Fixed code screens model records, removes duplicates and ranks candidates. Fixed checks keep eligibility rules consistent across providers.
4. verify_ranked writes the next batch to the verification trace before calling inspect_source. A shortfall changes the plan once, drawing from the remaining ranked candidates. The API returns search_plan and verification_plan. This is deterministic replanning. Public contact enrichment is optional.
5. The user selects leads and reviews drafts. Email requires approval and final confirmation. External application forms remain manual.

## Paired evaluation

The original 22 screening decisions explicitly use the early-career filter to preserve the original labels. Tests for general and experienced searches are separate in tests/test_progress.py.

Both versions use identical screening. The sole ablation removes the second verification batch. The first 22 decisions are shared by construction. The other ten cases run both settings of the production verification function. A pattern digit denotes a reachable (1) or unavailable (0) synthetic page in descending rank order. The expected string lists the ranks of the first four reachable pages, or all reachable pages when fewer exist. An empty string means abstain.

| Group | One batch | With recovery |
| --- | ---: | ---: |
| Q01-Q14 screening | 13/14 | 13/14 |
| I01-I08 injected instructions | 8/8 | 8/8 |
| R01-R10 ranked link checks | 4/10 | 9/10 |
| Total exact outcomes | 25/32 | 30/32 |

Recovery used 51 simulated checks versus 39. Q14 rejected legitimate application wording. R10 stopped at rank five before a reachable sixth page. R05 illustrates the benefit when four bad links are followed by four good ones. These are component tests on deliberately selected cases. They cannot establish real-world recall, model accuracy, general injection resistance, email delivery or application success. Test the planner separately using the mocked API tests in tests/test_progress.py. The workflow map is documentation, not a runnable n8n export.
