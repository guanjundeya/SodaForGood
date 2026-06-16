# Databricks Hackathon BMYY — Claude Code Setup

## Databricks Skills (offline install)

`databricks aitools install` and the `install.sh` online installer both require GitHub access, which is blocked on this network. Install skills manually by cloning the two source repos and copying from them.

### Step 1 — Clone the skill repos (one-time)

```bash
git clone https://github.com/databricks-solutions/ai-dev-kit.git ~/Projects/ai-dev-kit
git clone https://github.com/databricks/databricks-agent-skills.git ~/Projects/databricks-agent-skills
```

> If GitHub is unreachable, ask a teammate who already has the clones to share them.

### Step 2 — Install skills globally

Run both blocks. Order matters: run ai-dev-kit first, then databricks-agent-skills (a few skill names overlap and the agent-skills version should win).

**ai-dev-kit skills** (26 comprehensive reference skills):

```bash
for d in ~/Projects/ai-dev-kit/databricks-skills/*/; do
  s=$(basename "$d")
  [ -f "$d/SKILL.md" ] && rm -rf ~/.claude/skills/"$s" && cp -r "$d" ~/.claude/skills/"$s" && echo "✓ $s"
done
```

**databricks-agent-skills** (10 official CLI-managed skills):

```bash
for d in ~/Projects/databricks-agent-skills/skills/*/; do
  s=$(basename "$d")
  rm -rf ~/.claude/skills/"$s" && cp -r "$d" ~/.claude/skills/"$s" && echo "✓ $s"
done
```

### Updating

Pull each repo and re-run the copy commands above:

```bash
git -C ~/Projects/ai-dev-kit pull
git -C ~/Projects/databricks-agent-skills pull
```

---

## What gets installed

**From ai-dev-kit:**
`databricks-agent-bricks`, `databricks-ai-functions`, `databricks-aibi-dashboards`, `databricks-apps-python`, `databricks-bundles`, `databricks-config`, `databricks-dbsql`, `databricks-docs`, `databricks-execution-compute`, `databricks-genie`, `databricks-iceberg`, `databricks-jobs`, `databricks-lakebase-autoscale`, `databricks-lakebase-provisioned`, `databricks-metric-views`, `databricks-mlflow-evaluation`, `databricks-model-serving`, `databricks-python-sdk`, `databricks-spark-declarative-pipelines`, `databricks-spark-structured-streaming`, `databricks-synthetic-data-gen`, `databricks-unity-catalog`, `databricks-unstructured-pdf-generation`, `databricks-vector-search`, `databricks-zerobus-ingest`, `spark-python-data-source`

**From databricks-agent-skills:**
`databricks-app-design`, `databricks-apps`, `databricks-core`, `databricks-dabs`, `databricks-jobs`, `databricks-lakebase`, `databricks-model-serving`, `databricks-pipelines`, `databricks-serverless-migration`, `databricks-vector-search`
