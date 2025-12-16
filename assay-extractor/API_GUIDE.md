# Bioassay Extraction API Guide

REST API for parallel extraction of PubChem bioassay data to natural language.

## Quick Start

### Install Dependencies

```bash
pip install fastapi uvicorn pydantic
```

### Start the Server

```bash
uvicorn api.main:app --reload --host 0.0.0.0 --port 8000
```

The API will be available at `http://localhost:8000`. Interactive docs at `http://localhost:8000/docs`.

## Endpoints

### POST `/extract` — Start Extraction Job

Submit a batch extraction job to process all JSON files in a directory.

**Request Body:**

```json
{
  "input_dir": "D:/assays/batch1",
  "output_file": "D:/output/batch1.jsonl",
  "workers": 6
}
```

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `input_dir` | string | Yes | Path to directory containing assay JSON files |
| `output_file` | string | Yes | Path for output JSONL file |
| `workers` | int | No | Number of parallel workers (1-12, default: 6) |

**Response:**

```json
{
  "job_id": "a1b2c3d4",
  "status": "pending",
  "total_files": 150,
  "message": "Job started with 6 workers. Processing 150 files."
}
```

**Example:**

```bash
curl -X POST http://localhost:8000/extract \
  -H "Content-Type: application/json" \
  -d '{
    "input_dir": "D:/DeScAi/bioassay/assays",
    "output_file": "D:/output/extractions.jsonl",
    "workers": 8
  }'
```

---

### GET `/status/{job_id}` — Check Job Status

Get the current status and progress of an extraction job.

**Response:**

```json
{
  "job_id": "a1b2c3d4",
  "status": "processing",
  "total_files": 150,
  "completed": 87,
  "failed": 2,
  "output_file": null,
  "errors": ["42.json: No SIDs found in assay"],
  "started_at": "2024-01-15T10:30:00",
  "completed_at": null,
  "elapsed_seconds": null
}
```

**Job Status Values:**

| Status | Description |
|--------|-------------|
| `pending` | Job created, waiting to start |
| `processing` | Job is running |
| `complete` | Job finished successfully |
| `failed` | Job failed with errors |
| `cancelled` | Job was cancelled |

**Example:**

```bash
curl http://localhost:8000/status/a1b2c3d4
```

---

### GET `/jobs` — List All Jobs

Get a list of all jobs and their statuses.

**Response:**

```json
{
  "jobs": [
    {
      "job_id": "a1b2c3d4",
      "status": "complete",
      "total_files": 150,
      "completed": 148,
      "failed": 2,
      "output_file": "D:/output/batch1.jsonl",
      "errors": [],
      "started_at": "2024-01-15T10:30:00",
      "completed_at": "2024-01-15T10:35:42",
      "elapsed_seconds": 342.5
    }
  ]
}
```

**Example:**

```bash
curl http://localhost:8000/jobs
```

---

### DELETE `/jobs/{job_id}` — Delete Job

Delete a job and clean up its temporary files.

**Response:**

```json
{
  "message": "Job a1b2c3d4 deleted"
}
```

**Example:**

```bash
curl -X DELETE http://localhost:8000/jobs/a1b2c3d4
```

---

### GET `/health` — Health Check

Check if the API is running.

**Response:**

```json
{
  "status": "healthy",
  "active_jobs": 2
}
```

---

## Usage Workflow

### 1. Submit a Job

```bash
# Start extraction
response=$(curl -s -X POST http://localhost:8000/extract \
  -H "Content-Type: application/json" \
  -d '{"input_dir": "D:/assays", "output_file": "D:/output/all.jsonl", "workers": 6}')

job_id=$(echo $response | jq -r '.job_id')
echo "Started job: $job_id"
```

### 2. Poll for Completion

```bash
# Check status until complete
while true; do
  status=$(curl -s http://localhost:8000/status/$job_id | jq -r '.status')
  echo "Status: $status"
  
  if [ "$status" = "complete" ] || [ "$status" = "failed" ]; then
    break
  fi
  
  sleep 5
done
```

### 3. Check Results

```bash
# Get final status
curl -s http://localhost:8000/status/$job_id | jq
```

---

## PowerShell Examples

### Submit Job

```powershell
$body = @{
    input_dir = "D:\assays\batch1"
    output_file = "D:\output\batch1.jsonl"
    workers = 6
} | ConvertTo-Json

$response = Invoke-RestMethod -Uri "http://localhost:8000/extract" `
    -Method POST `
    -ContentType "application/json" `
    -Body $body

Write-Host "Job ID: $($response.job_id)"
```

### Check Status

```powershell
$jobId = "a1b2c3d4"
$status = Invoke-RestMethod -Uri "http://localhost:8000/status/$jobId"
Write-Host "Status: $($status.status), Completed: $($status.completed)/$($status.total_files)"
```

### Poll Until Complete

```powershell
$jobId = "a1b2c3d4"

do {
    $status = Invoke-RestMethod -Uri "http://localhost:8000/status/$jobId"
    Write-Host "Progress: $($status.completed)/$($status.total_files) - $($status.status)"
    Start-Sleep -Seconds 5
} while ($status.status -eq "processing" -or $status.status -eq "pending")

Write-Host "Final status: $($status.status)"
if ($status.output_file) {
    Write-Host "Output: $($status.output_file)"
}
```

---

## Python Client Example

```python
import requests
import time

BASE_URL = "http://localhost:8000"

def extract_assays(input_dir: str, output_file: str, workers: int = 6):
    """Submit extraction job and wait for completion."""
    
    # Submit job
    response = requests.post(f"{BASE_URL}/extract", json={
        "input_dir": input_dir,
        "output_file": output_file,
        "workers": workers
    })
    response.raise_for_status()
    job = response.json()
    job_id = job["job_id"]
    print(f"Started job {job_id}: {job['total_files']} files")
    
    # Poll until complete
    while True:
        status = requests.get(f"{BASE_URL}/status/{job_id}").json()
        print(f"  {status['completed']}/{status['total_files']} complete, {status['failed']} failed")
        
        if status["status"] in ("complete", "failed"):
            break
        
        time.sleep(2)
    
    # Return final status
    if status["errors"]:
        print(f"Errors: {status['errors']}")
    
    return status

# Usage
result = extract_assays(
    input_dir="D:/assays/batch1",
    output_file="D:/output/batch1.jsonl",
    workers=8
)
print(f"Done in {result['elapsed_seconds']:.1f}s")
```

---

## Architecture

The API uses a background task pattern for long-running extractions:

1. **POST /extract** creates a job and returns immediately with a `job_id`
2. A background task processes files in parallel using `ProcessPoolExecutor`
3. Each worker processes one assay file independently
4. Results are written to temp files, then concatenated to final output
5. **GET /status/{job_id}** returns real-time progress

### Parallel Processing

- Each assay is processed by a separate worker process
- Workers use the existing extraction pipeline (`aggregator.py`, `templates.py`)
- The `workers` parameter controls parallelism (default: 6, max: 12)
- Temp files are cleaned up after job completion

### Two-Tier Extraction

The API uses the same two-tier extraction as `batch_extract.py`:

- **Active compounds**: Full detailed narration with individual test descriptions
- **Inactive compounds**: Brief summary listing

This significantly reduces output size while preserving all scientifically relevant information.

---

## Configuration

### Database Path

The CID-SID database path is configured in `api/main.py`:

```python
DEFAULT_DB_PATH = r"D:\DeScAi\bioassay\numbers_output\cid_sid.db"
```

Modify this path if your database is in a different location.

### Worker Limits

Maximum workers are limited to 12 to prevent resource exhaustion. Adjust in `api/models.py`:

```python
workers: int = Field(default=6, ge=1, le=12, description="Number of parallel workers")
```

---

## Error Handling

- Individual file failures don't stop the job
- Errors are collected and reported in the job status
- Common errors:
  - "No SIDs found in assay" — Assay has no compound data
  - "No CIDs found for any SIDs" — No SIDs mapped in database
  - JSON parsing errors — Malformed input files

---

## OpenAPI Documentation

When the server is running, access interactive API docs at:

- **Swagger UI**: http://localhost:8000/docs
- **ReDoc**: http://localhost:8000/redoc
