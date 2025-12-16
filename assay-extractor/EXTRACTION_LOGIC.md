# Bioassay Natural Language Extraction Logic

## Overview

This system converts PubChem bioassay JSON files into natural language prose suitable for LLM training data. The output reads like a researcher verbally explaining experimental results to a colleague.

## Architecture

```
Assay JSON → Aggregator → Natural Language Renderer → Prose Output
                ↑
          CID-SID Database
```

### Data Flow

1. **Load assay JSON** and extract metadata (description, comments, activity criteria)
2. **Look up CIDs** for all SIDs in the assay using the CID-SID database
3. **Group tests by CID** so all substance preparations of a compound are together
4. **Preserve individual tests** (no aggregation that loses information)
5. **Narrate each test** in natural language with term expansion
6. **Summarize** with statistics across all tests

## Key Design Principles

### 1. Pure Natural Language Output

No structured formatting. Output should read like spoken explanation:

**Bad:**
```
- dose: 50.0 mg/kg/injection
- tcprcnt: 105%
- toxicity: 04/06 animals surviving
```

**Good:**
```
The compound was administered at 50.0 mg/kg per injection daily via 
intraperitoneal injection using water as the vehicle. The treated-to-control 
ratio was 105%, which falls below the activity threshold of 150%. Regarding 
toxicity, four of six animals survived to the toxicity evaluation day.
```

### 2. Individual Test Narration

Each experimental condition is described separately. If a compound was tested 8 times with different doses, all 8 tests are narrated individually:

```
In the 1st test, the compound was administered at 50.0 mg/kg...
In the 2nd test, the dose was increased to 100.0 mg/kg...
In the 3rd test...
```

### 3. Term Expansion

Technical abbreviations are expanded to natural language:

| Abbreviation | Expansion |
|--------------|-----------|
| `tcprcnt` | treated-to-control ratio percentage |
| `LogGI50_M` | log of the 50% growth inhibition concentration in molar units |
| `TGI` | total growth inhibition |
| `Tm_Shift` | melting temperature shift |
| `ip` | intraperitoneal |
| `sc` | subcutaneous |
| `Q01DX010 (ip)` | daily for 10 doses via intraperitoneal injection |

### 4. Context and Interpretation

Results are explained in context of activity thresholds:

```
The treated-to-control ratio was 105%, which falls below the activity 
threshold of 150%.
```

```
The log of the 50% growth inhibition concentration was -7.2175 (molar units), 
which is below the activity threshold of -6.0 and indicates the compound is 
active against this cell line.
```

### 5. Complete Information Preservation

All assay information is included:
- Full assay description and methodology
- All comments from the data source
- Activity criteria extracted from comments
- PMID references to published research
- All TID measurements (no filtering of "redundant" units)
- Individual test conditions and results

## File Structure

| File | Purpose |
|------|---------|
| `extractor.py` | Main extraction logic and CLI interface |
| `aggregator.py` | Parses assay JSON, preserves individual test data |
| `templates.py` | Natural language prose generation for each assay type |
| `term_expander.py` | Technical term expansion and formatting |
| `cid_sid_db.py` | CID-SID database interface for compound lookup |

## Assay Type Detection

The system detects assay types from metadata and applies appropriate narration:

| Type | Detection | Key Measurements |
|------|-----------|------------------|
| NCI Cell Line | `DTP/NCI` + "cell line growth inhibition" | LogGI50, LogTGI, LC50 |
| NCI In Vivo | `DTP/NCI` + "In Vivo" | tcprcnt, dose, schedule, toxicity |
| SGC Binding | `SGCOxCompounds` + "DSF" | Tm_Shift, concentrations |
| Generic | Fallback | All TIDs narrated |

## Output Structure

Each compound-assay pair generates prose in this order:

1. **Introduction**: Compound ID, assay ID, title, data source, PMIDs
2. **Assay Description**: Full methodology from the JSON
3. **Activity Criteria**: Threshold for determining activity
4. **Results Introduction**: Number of tests, substance preparations
5. **Individual Test Narrations**: Each test described in full
6. **Summary**: Overall outcome with statistics

## Example Outputs

### NCI In Vivo Assay

```
Compound CID 6197 was evaluated in bioassay AID 216 from the DTP/NCI database. 
This assay is titled "NCI In Vivo Anticancer Drug Screen. Data for tumor model 
P288 Lymphocytic Leukemia (intraperitoneal) in B6D2F1 (BDF1) mice".

The antitumor activity of compounds was measured in mice bearing transplantable 
tumors. Survival or tumor size were measured and the results are expressed as 
the measurement made in the treated group (T) divided by the measurement made 
in the vehicle treated control group (C). The tumor model used in this assay 
is P288 Lymphocytic Leukemia (intraperitoneal) in B6D2F1 (BDF1) mice.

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
for 10 doses via intraperitoneal injection using saline as the vehicle. The 
measured endpoint was survival time, mean or median. The treated-to-control 
ratio was 0%, which falls below the activity threshold of 150%.

[...continues for all 8 tests...]

Overall, the compound showed no activity in any of the 8 tests. Across all 
tests, the treated-to-control ratio had a mean of 60.6% with a standard 
deviation of 50.3%, ranging from 0% to 105%.
```

### NCI Cell Line Assay

```
Compound CID 6197 was evaluated in bioassay AID 27 from the DTP/NCI database. 
This assay is titled "NCI human tumor cell line growth inhibition assay. Data 
for the M19-MEL Melanoma cell line". Related research has been published 
(PMID 3335022, PMID 1462164, PMID 3051021).

Growth inhibition of the M19-MEL human Melanoma tumor cell line is measured 
as a screen for anti-cancer activity. Cells are grown in 96 well plates and 
exposed to the test compound for 48 hours. Compounds are tested at 5 different 
concentrations and three endpoints are estimated from this dose response curve: 
GI50, concentration required for 50% inhibition of growth, TGI, the concentration 
required for complete inhibition of growth, and LC50, the concentration required 
for 50% reduction in cell number.

According to the assay criteria, LogGI50 less than -6.0 indicates activity.

Compound CID 6197 was tested once using substance preparation SID 67121.

The test measured the compound's ability to inhibit cell growth. The log of the 
50% growth inhibition concentration was -7.2175 (molar units), which is below 
the activity threshold of -6.0 and indicates the compound is active against 
this cell line. The log of the total growth inhibition concentration was -5.4587 
(molar units). This value represents an average across 2 replicate measurements. 
The standard deviation of the measurements was 0.1827.
```

### SGC Protein Binding Assay

```
Compound CID 5281813 was evaluated in bioassay AID 393 from the SGCOxCompounds 
database. This assay is titled "Compound Screen Assay, Human PIM1".

The apparent binding of compounds to Human PIM1 has been measured using 
differential scanning fluorimetry (DSF) technique. In this approach, the 
unfolding of the protein is monitored via a fluorescent hydrophobicity-sensing 
dye: SYPRO orange (Invitrogen). The hyperbolic curve of increase in fluorescence 
intensity versus temperature shows the unfolding process. The point of inflexion 
of this trace provides the measured parameter known as Tm. A difference in Tm 
between a control without the compound and an experiment with the compound 
present is called a TmShift. Positive shifts indicate that the protein is more 
stable in the presence of the compound, indicating that the compound is bound.

Compound CID 5281813 was tested once using substance preparation SID 10318945.

The compound's binding affinity was assessed using differential scanning 
fluorimetry. The melting temperature shift was 3.8 degrees Celsius relative 
to control. The experiment used a compound concentration of 10 micromolar and 
protein concentration of 2 micromolar. The buffer conditions were: 10mM Na 
Citrate; pH 6.5; 150mM NaCl.
```

## Usage

```bash
# Extract first CID from an assay
python extractor.py samples/27.json

# Extract specific CID
python extractor.py samples/27.json --cid 6197

# Extract all CIDs
python extractor.py samples/27.json --all -o output.txt

# Limit output
python extractor.py samples/27.json --all --limit 100 -o output.txt

# Get assay summary
python extractor.py samples/27.json --summary
```

## CID-SID Database

The system uses a SQLite database mapping Compound IDs (CID) to Substance IDs (SID):

- Default path: `D:\DeScAi\bioassay\numbers_output\cid_sid.db`
- Override with `--db /path/to/database.db`

If a SID has no CID mapping, output uses "Substance SID {sid} (compound ID unknown)".

## Extending for New Assay Types

To add support for a new assay type:

1. Add detection logic in `aggregator.py` → `extract_full_metadata()`
2. Add term expansions in `term_expander.py` → `MEASUREMENT_TERMS`
3. Add narration logic in `templates.py` → `NaturalLanguageRenderer._narrate_*_test()`

The generic fallback handles unknown assay types by narrating all TID values.

