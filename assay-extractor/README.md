# Natural Language Bioassay Extractor

Convert PubChem bioassay JSON data into natural language prose suitable for LLM training.

## Overview

This tool processes PubChem bioassay JSON files and generates flowing natural language descriptions, as if a researcher were verbally explaining the results to a colleague. No markdown, no bullet points, no structured formatting - just prose.

## Quick Start

```bash
# Extract sample from an assay
python extractor.py samples/27.json

# Extract for specific CID
python extractor.py samples/27.json --cid 6197

# Extract ALL CIDs in an assay
python extractor.py samples/27.json --all -o output.txt

# Get assay summary
python extractor.py samples/27.json --summary
```

## Batch Extraction to JSONL

For processing multiple assay files into LLM training data:

```bash
# Extract all samples to JSONL (one record per assay)
python batch_extract.py --samples samples --output extractions.jsonl

# Limit compounds per assay (for testing)
python batch_extract.py --samples samples --output test.jsonl --limit 10
```

Output format - one JSON object per line with `aid` and `text` fields. The assay description appears once, followed by results for all compounds:

```jsonl
{"aid": 27, "text": "Bioassay AID 27 from DTP/NCI... [description once] ... The following 5000 compounds were evaluated: Compound CID 6197 showed LogGI50 of -5.2... Compound CID 12345 showed..."}
```

This eliminates redundancy - the assay methodology is described once, then each compound's results are listed sequentially.

## Requirements

- Python 3.10+
- CID-SID SQLite database (default: `D:\DeScAi\bioassay\numbers_output\cid_sid.db`)

## Example Output

```
Compound CID 6197 was evaluated in bioassay AID 216 from the DTP/NCI database. 
This assay is titled "NCI In Vivo Anticancer Drug Screen. Data for tumor model 
P288 Lymphocytic Leukemia (intraperitoneal) in B6D2F1 (BDF1) mice".

The antitumor activity of compounds was measured in mice bearing transplantable 
tumors. Survival or tumor size were measured and the results are expressed as 
the measurement made in the treated group (T) divided by the measurement made 
in the vehicle treated control group (C).

According to the assay criteria, treated-to-control ratio of 150% or greater 
indicates activity.

Compound CID 6197 was tested 8 times using substance preparation SID 67121. 
The results of each test are described below.

In the 1st test, the compound was administered at 50.0 mg/kg/injection daily 
via intraperitoneal injection using water as the vehicle. The measured endpoint 
was survival time, mean or median. The treated-to-control ratio was 0%, which 
falls below the activity threshold of 150%. Regarding toxicity: Experiment 
continued until the death of all animals; 04/06 animals surviving on tox 
evaluation day (usually day 5).

In the 2nd test, the compound was administered at 5.0 mg/kg/injection daily 
for 10 doses via intraperitoneal injection using saline as the vehicle...

[continues for all 8 tests]

Overall, the compound showed no activity in any of the 8 tests. Across all 
tests, the treated-to-control ratio had a mean of 60.6% with a standard 
deviation of 50.3%, ranging from 0% to 105%.
```

## Documentation

See [EXTRACTION_LOGIC.md](EXTRACTION_LOGIC.md) for detailed documentation on:
- Architecture and data flow
- Design principles (natural language, individual test narration, term expansion)
- Assay type detection
- Output structure
- Example outputs for all assay types
- Extending for new assay types

## REST API

For high-volume extraction, use the FastAPI-based REST API with parallel processing:

```bash
# Start the API server
uvicorn api.main:app --reload --host 0.0.0.0 --port 8000

# Submit a batch extraction job
curl -X POST http://localhost:8000/extract \
  -H "Content-Type: application/json" \
  -d '{"input_dir": "D:/assays/batch1", "output_file": "D:/output/batch1.jsonl", "workers": 6}'

# Check job status
curl http://localhost:8000/status/{job_id}
```

The API uses multiprocessing to extract multiple assays in parallel. See [API_GUIDE.md](API_GUIDE.md) for full documentation.

## Slurm / HPC Usage

For cluster-based parallel extraction using Slurm job arrays:

```bash
python extract_cli.py --input-dir /path/to/jsons --output /path/to/batch.jsonl --db /path/to/cid_sid.db
```

Each invocation processes all JSON files in the input directory and writes one JSONL file with one line per assay.

### CLI Options

| Flag | Required | Description |
|------|----------|-------------|
| `-i`, `--input-dir` | Yes | Directory containing assay JSON files |
| `-o`, `--output` | Yes | Output JSONL file (one line per assay) |
| `--db` | Yes | Path to CID-SID SQLite database |
| `--skip-existing` | No | Skip AIDs already in output file (enables resume) |

### Exit Codes

| Code | Meaning |
|------|---------|
| 0 | All files processed successfully |
| 1 | One or more files failed to process |

### Resume Capability

Use `--skip-existing` to resume interrupted runs:

```bash
# First run - processes all files
python extract_cli.py -i batch -o batch.jsonl --db /tmp/cid_sid.db --skip-existing

# After crash at file 500 - reads existing output, skips those AIDs, continues
python extract_cli.py -i batch -o batch.jsonl --db /tmp/cid_sid.db --skip-existing
```

The script reads existing output to find already-processed AIDs, then appends new results.

### Example Slurm Job Array

```bash
#!/bin/bash
#SBATCH --job-name=extract
#SBATCH --array=0-99
#SBATCH --cpus-per-task=2
#SBATCH --mem=8G
#SBATCH --time=01:00:00
#SBATCH --output=logs/extract_%a.out
#SBATCH --error=logs/extract_%a.err

# Copy DB to node-local storage (reduces I/O contention)
if [ ! -f /tmp/cid_sid.db ]; then
    cp /shared/data/cid_sid.db /tmp/cid_sid.db
fi

# Each array task processes one batch directory -> one output file
BATCH_DIR="/shared/batches/batch_$(printf '%04d' $SLURM_ARRAY_TASK_ID)"
OUTPUT_FILE="/shared/output/batch_$(printf '%04d' $SLURM_ARRAY_TASK_ID).jsonl"

python extract_cli.py \
    --input-dir "$BATCH_DIR" \
    --output "$OUTPUT_FILE" \
    --db /tmp/cid_sid.db \
    --skip-existing
```

### Resource Recommendations

| Resource | Suggested | Notes |
|----------|-----------|-------|
| CPUs | 1-2 | Single-threaded Python; 2 helps with I/O overlap |
| Memory | 8 GB | Large assays (700K+ lines) can spike |
| DB Location | `/tmp` or `/dev/shm` | Copy to node-local storage for best performance |

## Files

| File | Description |
|------|-------------|
| `extract_cli.py` | Slurm-compatible CLI for batch extraction |
| `extractor.py` | Main extraction logic and CLI |
| `batch_extract.py` | Batch processing to JSONL for LLM training |
| `aggregator.py` | Individual test data preservation |
| `templates.py` | Natural language prose generation |
| `term_expander.py` | Technical term expansion |
| `cid_sid_db.py` | CID-SID database interface |
| `api/` | REST API for parallel extraction |
| `EXTRACTION_LOGIC.md` | Detailed extraction documentation |
| `API_GUIDE.md` | REST API documentation |

## Key Features

- **Pure Natural Language**: Output reads like spoken explanation
- **Individual Test Narration**: Each test condition described separately
- **Term Expansion**: Exp.. `tcprcnt` → "treated-to-control ratio"
- **CID-SID Integration**: Automatic compound ID lookup

## License

MIT
