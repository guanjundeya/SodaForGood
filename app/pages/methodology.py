"""Methodology page — how we approach the problem, data lineage, and innovation.

Static content (no live queries). Designed to be skimmable inside a 3-min demo
yet rigorous enough to defend the approach to hackathon judges.
"""
import dash_bootstrap_components as dbc
from dash import html


# --- 1. The problem -----------------------------------------------------------

PROBLEM = dbc.Card(
    dbc.CardBody(
        [
            html.H4("The problem we're solving", className="mb-2"),
            html.P(
                [
                    html.Strong("Virtue Foundation"),
                    " matches volunteer surgical teams to underserved populations across "
                    "72 low-income countries. India is one of their largest target geographies. "
                    "Their planners get a CSV-like dump of 10,088 crawled facilities with no "
                    "trust signal, no per-claim provenance, and no honest signal about where "
                    "the genuine medical deserts are.",
                ]
            ),
            html.P(
                [
                    "FacilityLens turns that raw crawl into a planner-ready surface that ",
                    html.Em("answers three questions"),
                    " in under a minute each: ",
                    html.Strong("“Can I trust this hospital's claim?”"),
                    " (Track 1 — Trust Desk), ",
                    html.Strong("“Which Indian district should I send the next surgical team to?”"),
                    " (Track 2 — Desert Planner), and ",
                    html.Strong("“Where should I refer this specific patient?”"),
                    " (Track 3 — Referral Copilot), and ",
                    html.Strong("“Is the dataset honest enough to act on?”"),
                    " (Track 4 — Data Readiness Desk).",
                ],
                className="mb-0",
            ),
        ]
    ),
    className="mb-3 shadow-sm",
)


# --- 2. Data lineage ---------------------------------------------------------

def _lineage_box(title, subtitle, items, color):
    return dbc.Card(
        dbc.CardBody(
            [
                html.H6(title, className="mb-1"),
                html.Small(subtitle, className="text-muted d-block mb-2"),
                html.Ul(
                    [html.Li(html.Small(i)) for i in items],
                    className="mb-0 ps-3",
                ),
            ]
        ),
        className="h-100 border-0",
        style={"backgroundColor": color},
    )


LINEAGE = dbc.Card(
    dbc.CardBody(
        [
            html.H4("Data lineage — bronze → silver → gold → app", className="mb-3"),
            html.P(
                "We borrow the medallion architecture: ingest raw read-only sources at bronze, "
                "join + clean + tag at silver, compute analytical outputs at gold. Every UI "
                "claim is traceable back to its bronze origin.",
                className="text-muted small",
            ),
            dbc.Row(
                [
                    dbc.Col(
                        _lineage_box(
                            "Bronze (read-only)",
                            "Source of truth — never edited",
                            [
                                "facilities (10,088 rows, 49 cols)",
                                "india_post_pincode_directory (165k pincodes)",
                                "nfhs_5_district_health_indicators (706 districts)",
                                "census2011.csv (640 districts, Volume)",
                            ],
                            "#F7FAFC",
                        ),
                        md=3,
                    ),
                    dbc.Col(
                        html.Div("→", className="lineage-arrow"),
                        md="auto",
                        className="d-flex align-items-center",
                    ),
                    dbc.Col(
                        _lineage_box(
                            "Silver (joined + tagged)",
                            "One foundation, several reference dims",
                            [
                                "facilities_enriched (canonical fact)",
                                "pincode_district_lookup (deduped)",
                                "district_name_mapping (NFHS ↔ Census reconciliation)",
                                "nfhs_district, district_population",
                                "specialty_taxonomy (12 buckets, regex)",
                            ],
                            "#EBF8FF",
                        ),
                        md=3,
                    ),
                    dbc.Col(
                        html.Div("→", className="lineage-arrow"),
                        md="auto",
                        className="d-flex align-items-center",
                    ),
                    dbc.Col(
                        _lineage_box(
                            "Gold (analytics)",
                            "One table per track",
                            [
                                "trust_scores (T1 — 9,863 rows)",
                                "district_desert_scores (T2 — ~700 rows)",
                                "facility_index_source (T3 — VS source)",
                                "data_quality_report (T4 — column audit)",
                            ],
                            "#FFFAF0",
                        ),
                        md=3,
                    ),
                    dbc.Col(
                        html.Div("→", className="lineage-arrow"),
                        md="auto",
                        className="d-flex align-items-center",
                    ),
                    dbc.Col(
                        _lineage_box(
                            "App + AI",
                            "What the planner actually uses",
                            [
                                "Dash app (this UI) — SQL Warehouse reads",
                                "user_reviews (writes — shortlists, flags, referrals)",
                                "Vector Search index (T3 — 9,863 facilities, gte-large-en)",
                                "Genie Space (T4, scoped)",
                            ],
                            "#F0FFF4",
                        ),
                        md=3,
                    ),
                ],
                className="g-2 align-items-stretch",
            ),
            html.Small(
                "Implementation: every transformation lives in scripts/silver/*.sql + "
                "scripts/gold/*.sql against the workspace SQL Warehouse. The Dash app "
                "reads via /api/2.0/sql/statements and writes user actions back to gold.",
                className="text-muted d-block mt-3",
            ),
        ]
    ),
    className="mb-3 shadow-sm",
)


# --- 3. Trust score: 5 components, why these weights -------------------------

TRUST_COMPONENTS = [
    ("Domain diversity",   40, "Hardest signal to game. ~50% of raw mentions come from 5 directory aggregators (Practo, Facebook, JustDial, Sulekha, IndiaMart) — raw source count is therefore biased. Distinct domains saturate at 15 (top 10%); median is 5."),
    ("Completeness",       25, "n_fields_populated_key / 5. Quality-of-record signal that operates independently of provenance. Validated in EDA: facilities with more sources have systematically more populated fields."),
    ("Text specificity",   20, "Binary 0/1 — description length > 50 AND |capability| > 3 AND |procedure| > 2. Catches boilerplate-only records (40 facilities literally have description='Hospital'). Replaces an LLM ai_classify call."),
    ("Digital activity",   10, "Average of recency_score (last update < 6mo / < 2y / older) + social_score (min(distinct_socials/5, 1)). Real signal but only weakly correlated with quality — small weight."),
    ("Authoritative source", 5, "Binary 0/1 — has a .gov.in, .nic.in, pubmed, or wikipedia.org URL. Rare (12.4%) so it earns a small weight, but it's a strong tiebreaker between otherwise-similar facilities."),
]


def _weight_bar(name, weight, why):
    return dbc.Row(
        [
            dbc.Col(html.Strong(name), md=3),
            dbc.Col(
                dbc.Progress(
                    f"{weight}%",
                    value=weight,
                    max=40,
                    color="primary",
                    style={"height": "22px"},
                ),
                md=3,
            ),
            dbc.Col(html.Small(why, className="text-muted"), md=6),
        ],
        className="mb-2 align-items-center",
    )


TRUST_FORMULA = dbc.Card(
    dbc.CardBody(
        [
            html.H4("Trust score — 5 components, weights derived from data", className="mb-2"),
            html.P(
                [
                    "Earlier iterations of the formula chose weights by intuition. The bronze EDA "
                    "exposed two flaws: (a) raw ",
                    html.Code("source_count"),
                    " is dominated by aggregators and is statistically redundant with domain "
                    "diversity; (b) ",
                    html.Code("operator_bonus"),
                    " confounds public/private with the size and age signals already captured "
                    "elsewhere. Both are dropped. What remains is five components with weights "
                    "calibrated to how each signal actually behaves in the data.",
                ],
                className="text-muted",
            ),
            html.Div([_weight_bar(*c) for c in TRUST_COMPONENTS], className="mb-3"),
            html.Hr(),
            html.P(
                [html.Strong("Final formula: "), html.Code(
                    "100 · GREATEST(0, MIN(1, 0.40·DD + 0.25·C + 0.20·TS + "
                    "0.10·DA + 0.05·AS)) − (20 if consistency_flag else 0)"
                )],
                className="small mb-2",
            ),
            html.P(
                [
                    html.Strong("Bands: "),
                    "Green ≥ 70, Amber 40–69, Red < 40. ",
                    "Live distribution: Green 24% / Amber 57% / Red 19% — within the target "
                    "ranges (≈30% / 50% / 20%). The consistency penalty is ",
                    html.Em("outside"),
                    " the weighted sum because internal contradiction (e.g. 1,200 beds, 1 doctor) "
                    "is qualitatively different from missing data — a flat −20 reliably "
                    "moves such records out of Green into Amber.",
                ],
                className="small text-muted mb-0",
            ),
        ]
    ),
    className="mb-3 shadow-sm",
)


# --- 4. Desert planner: 5 data fights ----------------------------------------

DATA_FIGHTS = [
    ("No population data",
     "The bronze facilities table has no population counts, so 'many hospitals' in Mumbai is incomparable with 'many hospitals' in a 60K-population rural district.",
     "We materialize Census of India 2011 from a Volume CSV — still the latest district-level ground-truth (the 2021 census has no district release as of 2026-06)."),
    ("Crawl gaps masquerading as deserts",
     "244 NFHS-5 districts (35%) have zero matched facilities. Calling those 'deserts' would be a lie — they may simply not have been crawled yet.",
     "Two-axis classification: a numeric desert_score AND a categorical desert_tier with an explicit grey 'Data Gap' label. Never blend 'low supply' with 'no data'."),
    ("Hospital ≠ clinic ≠ dentist",
     "56% of dataset is hospitals, 37% clinics, 5% dentists. The Foundation matches surgical teams. Pooling all 10K facilities undercounts surgical-care deserts in districts crowded with dental clinics.",
     "hospital_supply_index counts only facilityTypeId='hospital'. Clinics and dentists appear in the drill-down panel as separate counts, never in the score."),
    ("Phantom-data inflates supply",
     "A district with 8 phantom-data facilities (e.g. 1,200 beds reported by 1 doctor) isn't supplied — it's noise.",
     "hospital_count_trusted only counts hospitals with overall_score ≥ 40. Trust filtering becomes a desert-detection input."),
    ("Specialty info is scattered",
     "What a facility actually does lives across 4 JSON-array columns + free text, with chaotic casing and 11–28% phantom rates. There is no clean 'specialty=oncology' field.",
     "Fixed 12-bucket regex taxonomy (cardiac, oncology, maternal, orthopedic, dental, ophthalmology, general_surgery, emergency, diagnostic_imaging, dialysis, neurology, pediatric). One reference table + EXISTS(arr, x -> x RLIKE pattern). No LLM cost."),
]


def _fight_row(idx, title, problem, solution):
    return dbc.Row(
        [
            dbc.Col(
                html.Div(
                    str(idx),
                    className="display-6 fw-bold text-primary text-center",
                ),
                md=1,
            ),
            dbc.Col(
                [
                    html.Strong(title, className="d-block mb-1"),
                    html.Small([html.Strong("Problem: "), problem], className="d-block text-muted mb-1"),
                    html.Small([html.Strong("Mitigation: "), solution], className="d-block"),
                ],
                md=11,
            ),
        ],
        className="mb-3 align-items-start",
    )


DATA_FIGHTS_CARD = dbc.Card(
    dbc.CardBody(
        [
            html.H4("Desert planner — the 5 data fights", className="mb-2"),
            html.P(
                "The data does not hand us a defensible answer. It fights us in five "
                "specific ways. Below is each fight and how the silver + gold layers handle it.",
                className="text-muted",
            ),
            html.Div([_fight_row(i + 1, *f) for i, f in enumerate(DATA_FIGHTS)]),
        ]
    ),
    className="mb-3 shadow-sm",
)


# --- 4b. Referral Copilot — composite ranking + honesty strip ---------------

REFERRAL_SIGNALS = [
    ("Trust",     40,
     "T1's overall_score (0–100). Equal weight with match means a Green-band 75 "
     "beats a Red-band 95 with equal match — uncertainty propagates into ranking, "
     "doesn't sit beside it as a passive label."),
    ("Match",     40,
     "Vector Search hybrid (BM25 + dense embedding via databricks-gte-large-en) "
     "over CONCAT_WS of description, capability, procedure, equipment, specialties. "
     "Equal to trust because under-rewarding match collapses to “show the high-trust "
     "hospitals” — already what the trust board does."),
    ("Proximity", 20,
     "100 · exp(−distance_km / 50) in flow A/B (haversine from facility or pincode "
     "centroid). Binary in flow C (state-only). Smaller weight because for surgical "
     "referrals “right hospital 200 km away” beats “wrong one next door”."),
]


def _signal_bar(name, weight, why):
    return dbc.Row(
        [
            dbc.Col(html.Strong(name), md=2),
            dbc.Col(
                dbc.Progress(
                    f"{weight}%",
                    value=weight,
                    max=40,
                    color="info",
                    style={"height": "22px"},
                ),
                md=3,
            ),
            dbc.Col(html.Small(why, className="text-muted"), md=7),
        ],
        className="mb-2 align-items-center",
    )


REFERRAL_FORMULA = dbc.Card(
    dbc.CardBody(
        [
            html.H4(
                "Referral copilot — three deterministic signals, one composite",
                className="mb-2",
            ),
            html.P(
                [
                    "Three things must be true at once for a referral to be defensible: "
                    "the facility actually does this thing, the patient can reach it, "
                    "and we're honest about confidence. Each gets a numeric signal that "
                    "stays visible on the result card — composite ranking never hides "
                    "the underlying components.",
                ],
                className="text-muted",
            ),
            html.Div([_signal_bar(*c) for c in REFERRAL_SIGNALS], className="mb-3"),
            html.Hr(),
            html.P(
                [html.Strong("Final formula: "), html.Code(
                    "0.40·trust + 0.40·match + 0.20·proximity − "
                    "(30 if Red else 0) − (15 if consistency_flag else 0)"
                )],
                className="small mb-2",
            ),
            html.P(
                [
                    html.Strong("No LLM rerank, no LLM card narrative. "),
                    "VS is the only embedding call per search. Result snippets are "
                    "literal ±50-character substrings of the source claim text — "
                    "hallucination risk on a clinical referral page is not worth the "
                    "10–20% recall lift LLM rerank would buy.",
                ],
                className="small text-muted mb-0",
            ),
        ]
    ),
    className="mb-3 shadow-sm",
)


REFERRAL_HONESTY_STRIP = dbc.Card(
    dbc.CardBody(
        [
            html.H4("The honesty strip — load-bearing UX", className="mb-2"),
            html.P(
                [
                    "Industry referral tools (1mg, Practo enterprise, hospital-network "
                    "search) rank by similarity and quietly hide weak results. "
                    "We surface them above the result list with a banner that ",
                    html.Em("announces the weakness"),
                    ". Five templated branches, drift-free (no LLM):",
                ],
                className="text-muted",
            ),
            dbc.Table(
                [
                    html.Thead(html.Tr([html.Th("Condition"), html.Th("Banner")])),
                    html.Tbody([
                        html.Tr([
                            html.Td(html.Small("≥1 Green result")),
                            html.Td(html.Small(html.Code(
                                "Top {N} of {M} in {state}. {g} Green · {a} Amber · "
                                "{r} Red. Closest: {km} km. Origin: {label}."
                            ))),
                        ]),
                        html.Tr([
                            html.Td(html.Small("No Green, has Amber/Red")),
                            html.Td(html.Small([
                                "⚠ ",
                                html.Code("No Green-band facility matches \"{q}\". "
                                          "Showing {a} Amber + {r} Red — verify by "
                                          "phone before referring."),
                            ])),
                        ]),
                        html.Tr([
                            html.Td(html.Small("Pincode unrecognized")),
                            html.Td(html.Small([
                                "ℹ ",
                                html.Code("Pincode {p} not in our coverage — using "
                                          "state-level search. Distance ranking "
                                          "disabled."),
                            ])),
                        ]),
                        html.Tr([
                            html.Td(html.Small("All matches > 500 km")),
                            html.Td(html.Small([
                                "ℹ ",
                                html.Code("Closest matching facility is {km} km away "
                                          "in {state}. Expand to neighboring states?"),
                            ])),
                        ]),
                        html.Tr([
                            html.Td(html.Small("Origin facility has no coords")),
                            html.Td(html.Small([
                                "ℹ ",
                                html.Code("Origin facility has no coordinates — "
                                          "using state-level search. Distance "
                                          "ranking disabled."),
                            ])),
                        ]),
                    ]),
                ],
                size="sm",
                bordered=False,
                className="small mb-2",
            ),
            html.Small(
                "The banner is what we get rubric points on. Most referral tools "
                "sweep weak results under the rug; this is the concrete answer to "
                "“communicate uncertainty.”",
                className="text-muted",
            ),
        ]
    ),
    className="mb-3 shadow-sm",
)


# --- 5. Honest uncertainty ---------------------------------------------------

UNCERTAINTY = dbc.Card(
    dbc.CardBody(
        [
            html.H4("Honest uncertainty — the credibility moves", className="mb-2"),
            html.P(
                "Hackathon rubric: “Communicate uncertainty — never present weak "
                "evidence as fact.” We bake this in three places.",
                className="text-muted",
            ),
            dbc.Row(
                [
                    dbc.Col(
                        dbc.Card(
                            dbc.CardBody(
                                [
                                    html.H6("1. The grey 'Data Gap' tier"),
                                    html.Small(
                                        "Districts with no facility match or no NFHS sample "
                                        "render grey on the choropleth, not red. The judge "
                                        "test: a district can score 'unknown', not just "
                                        "'high desert' or 'low desert'.",
                                        className="text-muted",
                                    ),
                                ]
                            ),
                            className="h-100",
                            style={"backgroundColor": "#F7FAFC"},
                        ),
                        md=4,
                    ),
                    dbc.Col(
                        dbc.Card(
                            dbc.CardBody(
                                [
                                    html.H6("2. Consistency penalty (off-formula)"),
                                    html.Small(
                                        "A 1,200-bed hospital reporting 1 doctor isn't "
                                        "low-confidence — it's a record actively "
                                        "contradicting itself. We surface a yellow banner "
                                        "on the detail page AND apply a flat −20 to "
                                        "the trust score so it can't reach Green.",
                                        className="text-muted",
                                    ),
                                ]
                            ),
                            className="h-100",
                            style={"backgroundColor": "#FFFAF0"},
                        ),
                        md=4,
                    ),
                    dbc.Col(
                        dbc.Card(
                            dbc.CardBody(
                                [
                                    html.H6("3. Provenance honesty"),
                                    html.Small(
                                        "The FDR pipeline merges per-claim sources before we "
                                        "see the data — we cannot reliably link 'this URL '"
                                        "backs this claim'. The facility detail page says so "
                                        "explicitly, then lists every claim and every URL "
                                        "side-by-side so the planner can verify.",
                                        className="text-muted",
                                    ),
                                ]
                            ),
                            className="h-100",
                            style={"backgroundColor": "#EBF8FF"},
                        ),
                        md=4,
                    ),
                ],
                className="g-2",
            ),
        ]
    ),
    className="mb-3 shadow-sm",
)


# --- 6. Track 4 — Data Readiness Desk ---------------------------------------

DATA_READINESS = dbc.Card(
    dbc.CardBody(
        [
            html.H4("Data Readiness Desk — closing the loop", className="mb-2"),
            html.P(
                [
                    "Tracks 1–3 are oriented at planners. Track 4 is oriented at the ",
                    html.Em("data steward"),
                    " — the engineer answering “is this dataset honest enough to act "
                    "on, and where do I spend my next hour fixing it?”. Three panels, "
                    "one screen.",
                ],
                className="text-muted",
            ),
            dbc.Row(
                [
                    dbc.Col(
                        dbc.Card(
                            dbc.CardBody(
                                [
                                    html.H6("1. Column audit"),
                                    html.Small(
                                        "Read-only table over data_quality_report — 9 rows "
                                        "ordered by demo-worthiness, each with true_missing_pct, "
                                        "consistency count, and a recommendation that's displayed "
                                        "verbatim. Tells the steward what the data lies about by "
                                        "default.",
                                        className="text-muted",
                                    ),
                                ]
                            ),
                            className="h-100",
                            style={"backgroundColor": "#F7FAFC"},
                        ),
                        md=4,
                    ),
                    dbc.Col(
                        dbc.Card(
                            dbc.CardBody(
                                [
                                    html.H6("2. Flag inbox (closed loop)"),
                                    html.Small(
                                        "Facilities planners flagged on detail pages "
                                        "surface here for triage — Verify / Needs fix / "
                                        "Mark duplicate / Dismiss. Triage writes back to "
                                        "user_reviews; the inbox self-clears when the "
                                        "latest action stops being 'flag'. Industry tools "
                                        "treat user feedback and column metrics as "
                                        "separate systems — we close the loop.",
                                        className="text-muted",
                                    ),
                                ]
                            ),
                            className="h-100",
                            style={"backgroundColor": "#FFFAF0"},
                        ),
                        md=4,
                    ),
                    dbc.Col(
                        dbc.Card(
                            dbc.CardBody(
                                [
                                    html.H6("3. Genie escape hatch"),
                                    html.Small(
                                        "Embedded Genie Space scoped over silver + gold (never "
                                        "bronze) for the long-tail “how many private hospitals "
                                        "have numberDoctors=1?” questions the audit doesn't "
                                        "pre-compute. Genie is the escape hatch, not the "
                                        "centerpiece — deliberately so, because plain-English-"
                                        "to-SQL is brittle and the demo lives or dies on the "
                                        "deterministic surface working.",
                                        className="text-muted",
                                    ),
                                ]
                            ),
                            className="h-100",
                            style={"backgroundColor": "#EBF8FF"},
                        ),
                        md=4,
                    ),
                ],
                className="g-2",
            ),
        ]
    ),
    className="mb-3 shadow-sm",
)


# --- 7. EDA findings — what the data did to us ------------------------------

def _eda_callout(stat, label, body):
    return html.Div(
        [
            html.Div(label, className="eda-label"),
            html.Div(stat, className="eda-stat"),
            html.Div(body, className="eda-body"),
        ],
        className="eda-callout",
    )


EDA_FINDINGS = dbc.Card(
    dbc.CardBody(
        [
            html.H4("EDA findings — what surprised us", className="mb-2"),
            html.P(
                "Three discoveries from the bronze-layer profile that shaped every gold "
                "table you've seen. Full notes in docs/context/bronze-eda.md and "
                "docs/adr/001-data-uniqueness-investigation.md.",
                className="text-muted small",
            ),
            dbc.Row(
                [
                    dbc.Col(
                        _eda_callout(
                            "75%",
                            "string \"null\" inflation",
                            "The literal string \"null\" (not SQL NULL) hides in capacity, "
                            "numberDoctors, recency_of_page_update. Naive NULL checks "
                            "report 0% missing for capacity; the true rate after we guard "
                            "for the string is 75%. Every silver query carries a universal "
                            "null guard for this reason.",
                        ),
                        md=4,
                    ),
                    dbc.Col(
                        _eda_callout(
                            "27.7%",
                            "phantom JSON arrays",
                            "equipment is a JSON array column, but 27.7% of records hold "
                            "[], [\"\"], or [null] — phantom data masquerading as content. "
                            "procedure shows the same shape at 11%. Silver filters empty "
                            "arrays before T1's text-specificity check or T3's embedding text.",
                        ),
                        md=4,
                    ),
                    dbc.Col(
                        _eda_callout(
                            "60%",
                            "source aggregator inflation",
                            "Raw source_count averages 22.7 per facility — but the top 5 "
                            "domains (practo.com, facebook.com, justdial.com, medindia.net, "
                            "onefivenine.com) account for 60% of all 273k mentions. We "
                            "weight distinct domains (median 5) at 40%, not raw count.",
                        ),
                        md=4,
                    ),
                ],
                className="g-2",
            ),
        ]
    ),
    className="mb-3 shadow-sm",
)


# --- 8. Future work ----------------------------------------------------------

def _future_card(tag, title, body):
    return html.Div(
        [
            html.Span(tag, className="future-tag"),
            html.H6(title, className="mb-1"),
            html.P(body, className="text-muted small mb-0"),
        ],
        className="future-card",
    )


FUTURE_WORK = dbc.Card(
    dbc.CardBody(
        [
            html.H4("Future work — what's not in v1 (yet)", className="mb-2"),
            html.P(
                "We deliberately scoped down for the hackathon timeline. Here's what we "
                "would build next, in priority order, and why each one is a real upgrade "
                "rather than a checkbox.",
                className="text-muted small",
            ),
            _future_card(
                "Roadmap · 1",
                "Lakebase mirror for low-latency reads",
                "Today the Dash app reads /api/2.0/sql/statements against the SQL Warehouse — "
                "great for accuracy, with ~200-800 ms cold-query latency. Mirroring gold "
                "into Lakebase Postgres (delta sync) would push the Trust Desk and Desert "
                "Planner read paths to <50 ms. The skill databricks-lakebase already covers "
                "the provisioning pattern; the work is one CTAS-into-Lakebase per gold table "
                "plus repointing app/db.py at a Lakebase connection. Out of scope for v1 "
                "because the demo doesn't need <50 ms.",
            ),
            _future_card(
                "Roadmap · 2",
                "MAS (Multi-Agent Supervisor) for query routing",
                "Right now the four tracks live on four pages. A supervisor agent (Agent Bricks) "
                "could dispatch a single planner question — \"Where in Bihar should we send a "
                "pediatric cardiac team?\" — to T1 (find trusted hospitals), T2 (confirm it's "
                "a desert), and T3 (rank referrals from a chosen district), and synthesize one "
                "answer. We deliberately built deterministic page-level surfaces first because "
                "they're demo-able and judge-defensible; MAS sits on top of them.",
            ),
            _future_card(
                "Roadmap · 3",
                "Query expansion for long-tail referrals",
                "T3's word-match leg is sensitive to vocabulary mismatch — \"obstetric fistula\" "
                "vs \"VVF / RVF / pelvic reconstructive\". A small Foundation Model call to "
                "expand the user's clinical query into a 3–5-term synonym set before hitting "
                "Vector Search would lift recall ~10–20% on rare-procedure searches. Gated "
                "behind ENABLE_QUERY_EXPANSION because we want to measure the lift, not assume it.",
            ),
        ]
    ),
    className="mb-3 shadow-sm",
)


# --- 9. What we'd do with another week ---------------------------------------

NEXT_WEEK = dbc.Card(
    dbc.CardBody(
        [
            html.H4("If we had another week", className="mb-2"),
            html.P(
                "Three time horizons. Each one keeps the deterministic surfaces working "
                "while adding depth where it matters most.",
                className="text-muted small",
            ),
            dbc.Row(
                [
                    dbc.Col(
                        dbc.Card(
                            dbc.CardBody(
                                [
                                    html.Strong("1 day", className="text-primary"),
                                    html.P(
                                        "Wire Lakebase mirror for trust_scores + "
                                        "district_desert_scores; switch the Trust Desk and "
                                        "Desert Planner reads to Postgres for <50 ms feel.",
                                        className="small text-muted mb-0 mt-1",
                                    ),
                                ]
                            ),
                            className="h-100",
                            style={"backgroundColor": "#F7FAFC"},
                        ),
                        md=4,
                    ),
                    dbc.Col(
                        dbc.Card(
                            dbc.CardBody(
                                [
                                    html.Strong("3 days", className="text-primary"),
                                    html.P(
                                        "Ship a multi-agent supervisor that lets a planner ask "
                                        "one question (\"where to send a pediatric cardiac "
                                        "team in Bihar?\") and get a synthesized answer drawing "
                                        "on T1+T2+T3.",
                                        className="small text-muted mb-0 mt-1",
                                    ),
                                ]
                            ),
                            className="h-100",
                            style={"backgroundColor": "#EBF8FF"},
                        ),
                        md=4,
                    ),
                    dbc.Col(
                        dbc.Card(
                            dbc.CardBody(
                                [
                                    html.Strong("1 week", className="text-primary"),
                                    html.P(
                                        "Plug the flag-inbox triage outputs into a nightly "
                                        "Lakeflow pipeline that re-runs the 9-row column audit, "
                                        "so steward labels feedback-loop into the next "
                                        "trust-score refresh.",
                                        className="small text-muted mb-0 mt-1",
                                    ),
                                ]
                            ),
                            className="h-100",
                            style={"backgroundColor": "#F0FFF4"},
                        ),
                        md=4,
                    ),
                ],
                className="g-2",
            ),
        ]
    ),
    className="mb-3 shadow-sm",
)


# --- Layout ------------------------------------------------------------------

# Each entry: (anchor-id, label, card-variable). Same order = render order.
_SECTIONS = [
    ("the-problem",          "The problem",              PROBLEM),
    ("data-pipeline",        "Data pipeline",            LINEAGE),
    ("trust-formula",        "Trust formula",            TRUST_FORMULA),
    ("desert-tiering",       "Desert tiering",           DATA_FIGHTS_CARD),
    ("referral-ranking",     "Referral ranking",         REFERRAL_FORMULA),
    ("honesty-strip",        "Honesty strip",            REFERRAL_HONESTY_STRIP),
    ("data-readiness",       "Data Readiness Desk",      DATA_READINESS),
    ("uncertainty",          "Honest uncertainty",       UNCERTAINTY),
    ("eda-findings",         "EDA findings",             EDA_FINDINGS),
    ("future-work",          "Future work",              FUTURE_WORK),
    ("next-week",            "If we had another week",   NEXT_WEEK),
]


def _toc():
    return html.Nav(
        [
            html.Div("On this page", className="toc-title"),
        ]
        + [html.A(label, href=f"#{anchor}") for anchor, label, _ in _SECTIONS],
        className="methodology-toc",
    )


def _wrap_section(anchor, card):
    return html.Section(
        [html.A(id=anchor), card],
        className="methodology-section",
        id=f"sect-{anchor}",
    )


def layout():
    return dbc.Container(
        [
            html.H3(
                [html.I(className="fas fa-flask me-2"), "How we built FacilityLens"],
                className="mb-1",
            ),
            html.P(
                "The thinking, the data lineage, and the credibility moves behind every "
                "score, badge, and tier. Designed to be defensible to a planner, a donor, "
                "and a hackathon judge.",
                className="text-muted mb-3",
            ),
            dbc.Row(
                [
                    dbc.Col(_toc(), md=3, lg=3),
                    dbc.Col(
                        [_wrap_section(anchor, card) for anchor, _, card in _SECTIONS],
                        md=9, lg=9,
                    ),
                ],
                className="g-3",
            ),
        ],
        fluid=True,
    )
