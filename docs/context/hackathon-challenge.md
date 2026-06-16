# DAIS Hackathon — Healthcare Facility Intelligence (India)

## The Mission (Virtue Foundation)

For the past 15 years, under the vision of Dr. Elvani, Virtue Foundation has been building a platform focused on actionable data about healthcare on the ground — where are the hospitals, what are they actually doing, and who can deliver care at a specialist level.

- **143 million patients** every year waiting for surgery in low and low-income countries
- If you can create efficiencies in the data, you're talking about millions of lives
- The foundational data system now covers **72 low and low-income countries**
- It's a knowledge graph of all healthcare facilities and healthcare NGOs
- The goal: match the right medical/surgical teams to the locations where they can target the patients who need them, based on skill and specialty

Virtue Foundation has been able to extrapolate **medical deserts** — large populations with a particular gap in care — so you can better target teams to those locations. Physicians and surgeons can look through this data to better match themselves to where they could be most effective.

---

## Overview (The Challenge)

You are given **10,000 messy records** of healthcare facilities across India: structured fields plus uneven free-text on claimed capabilities, equipment, and services.

**Goal:** Build a Databricks App that helps a **non-technical planner** extract structure, show evidence, communicate uncertainty honestly, and persist their work.

- **10,000** records
- **51** columns
- **India** focus

---

## Why India?

India is denser than any large nation on Earth:

- **1.4 billion** people
- **~484 people/km²** (~8x the world average of ~62)
- Comparison: China 153, Indonesia 148, US 37, Brazil 25, Russia 9
- **47,169 facilities** overall — more than any other country in the FDR dataset

From the speaker: *"India is really challenging for this work. We found so many weird edge cases, the population density is just off the charts. Working in India is one of the most challenging countries."*

---

## Where the Dataset Comes From

The hackathon data is the output of the **Foundational Data Refresh (FDR)**: a pipeline that turns the open web into structured healthcare infrastructure data.

**Pipeline:**
1. **Web sources** — Bright Data crawl + Overture (essentially open-source Google Maps). Takes structured, semi-structured, and unstructured data into the Lakehouse platform.
2. **GenAI extraction** — Uses OpenAI for "information extraction" (the technical term). Takes unstructured/semi-structured data and creates structured output.
3. **Entity resolution** — Think about a website that lists 10 different hospitals — extract each as a unique row. If the same hospital is referenced on a different website, match them together. After this step, "these 7 records correspond to Hospital A, and these 6 records to Hospital B" — smush them together into one record based on confidence scores.
4. **FDR dataset** — 10k India records. Voilà.

### Field Coverage

> TREAT NOISY FIELDS AS CLAIMS TO VERIFY, NOT GROUND TRUTH

| Field | Coverage | Field | Coverage |
|-------|----------|-------|----------|
| description | 100% | capability | 99.7% |
| procedure | 92.5% | equipment | 77% |
| year_established | 48% | capacity | 25% |

From the speaker: *"We don't have perfect coverage of every single field. You might want to ensure that unique patterns actually are unique, if they're not, and just overall understand the data before you get too deep."*

---

## Tracks (Pick One)

### 1. Facility Trust Desk
> Can a facility actually do what it claims?

From the speaker: *"We're going to look to see whether a facility can actually achieve what it claims. There are many different types of facilities — they might claim they can do X, but maybe they can't."*

### 2. Medical Desert Planner
> Where are the real, highest-risk gaps in care?

From the speaker: *"A medical desert is an area of the world where there's not sufficient medical care — a gap between the population and the ability for doctors to serve that population."*

### 3. Referral Copilot
> Where should a patient or coordinator go?

From the speaker: *"What we look to do is create a copilot that helps place doctors in the location that best leverages their skills."* This track was closely collaborated on with the R&D teams.

### 4. Data Readiness Desk
> What must be fixed before planning can trust the data?

From the speaker: *"We're looking to basically figure out — if we're going to have this data set, how can we vet it?"*

---

## Core Requirements

Your project **must**:

1. **Run as a Databricks App on Free Edition.**
2. **Use the provided facility dataset.**
3. **Support a clear non-technical user workflow.**
4. **Cite the underlying facility text** for any important claim, recommendation, score, or ranking.
5. **Communicate uncertainty** instead of presenting weak evidence as fact.
6. **Persist user actions** such as notes, overrides, shortlists, scenarios, or review decisions.

### Key Emphasis from the Speaker

> *"One of the things my team has struggled with is communicating uncertainty. Your website says it can do post-cardiology — how do you know that's true? Delegate this notion of certainty to the user. And then on top of that, build complex queries that combine a bunch of information and propagate uncertainty. That's an unsolved area in industry — people have a bunch of ideas, but that's what a great solution tackles."*

---

## Prizes

$10,000 in prize money.

---

## Helpful Links

- **developers.databricks.com/hackathon** — get set up to hack
- **mlh.link/DatabricksDevpost** — submit your project on Devpost
- **mlh.link/DatabricksDiscord** — event announcements

---

## Project State

This repo is a fresh **Databricks Asset Bundle** scaffold (default taxi sample). All hackathon-specific code still needs to be built.
