# Lab results for healthsync

<!-- delivery:csv -->**First, check your tools.** If you have the healthsync connector (its tools include `lab_import_guide` and `add_lab_results`), stop reading this file: call `lab_import_guide` and send the results straight to `add_lab_results`. Do not make a file or upload one through the website. Use this file only when those tools are not available.

You are helping me turn my medical lab results into one CSV file that I will upload to my personal health app, healthsync. The app reads the exact format below, so follow it precisely.<!-- /delivery -->
<!-- delivery:mcp -->You are helping me load my medical lab results into my personal health app, healthsync, through its `add_lab_results` tool. The tool takes rows in the exact format below and checks every one, so follow it precisely. Send the rows to the tool directly: do not make a CSV file and do not upload anything through the healthsync website, even if you can see its Upload page.<!-- /delivery -->
 Accuracy matters more than speed: these numbers go into charts I will use with my doctors.

## Where the results come from

I will give you some mix of these. Use every one I provide:

- Results pages in my patient portal, open in this browser. I sign in myself. Never type a password, and stop and ask me if a page needs a login or a verification code.
- Lab report PDFs or screenshots I attach.
- A spreadsheet where I have tracked results over the years.

Go through every result date you can reach, oldest to newest, including older panels that sit behind "past results", "history" or "view all" links.

## The rows

<!-- delivery:csv -->Produce one CSV file, UTF-8, comma-separated, with this header row exactly:

```
collected,test,analyte,value,units,ref_range,flag,ordering_doctor,source
```

<!-- /delivery -->
<!-- delivery:mcp -->Each row is an object with these fields: `collected`, `test`, `analyte`, `value`, `units`, `ref_range`, `flag`, `ordering_doctor`, `source`.

<!-- /delivery -->
One row per analyte per collection date.

| Column | What goes in it | Required |
|---|---|---|
| `collected` | Date the sample was collected, `YYYY-MM-DD`. Use the collection date, not the date the result was reported or signed. | yes |
| `test` | The panel or order name as the lab wrote it, for example `Lipid panel` or `Comprehensive metabolic panel`. Use the analyte name again when the result was ordered on its own. At most 128 characters. | recommended |
| `analyte` | The measured item, using the standard name from the table below when one applies, otherwise the lab's own name. At most 128 characters. | yes |
| `value` | The result exactly as reported, with any qualifier kept: `134`, `5.4`, `<0.5`, `>90`, `Negative`, `Non-reactive`. At most 32 characters. Do not convert units or round. | yes |
| `units` | Units exactly as reported, for example `mg/dL`, `%`, `nmol/L`, `ng/mL`, `mIU/L`. Leave blank when there are none. | if any |
| `ref_range` | The reference range as printed, for example `<100`, `65-99`, `>=40`, `0.40-4.50`. Leave blank when none is printed. At most 64 characters. | if any |
| `flag` | `H` for high, `L` for low, `A` for abnormal (non-numeric), `C` for critical, blank when normal or unflagged. Use the lab's own flag; do not add one yourself. | if any |
| `ordering_doctor` | The ordering clinician as written. Leave blank if it is not shown. | optional |
| `source` | Where you read this row: `portal`, `pdf`, `screenshot` or `spreadsheet`. At most 32 characters. | optional |

<!-- delivery:csv -->Quote any field that contains a comma, with double quotes, and double any quote inside it.
<!-- /delivery -->

### Standard analyte names

Use these names when the result is one of these, whatever the lab calls it, so my charts can find them:

{{ANALYTE_TABLE}}

Write any other analyte under the lab's own name, written the same way every time it appears.

## Rules

1. Copy numbers exactly. Never estimate, convert units, average or fill in a value that is not on the page. If a value is unreadable, leave the row out and list it in your summary.
2. One row per analyte per collection date. If the same analyte appears twice on one date (a repeat draw or a corrected result), keep the final or corrected value and say so in your summary.
3. Include calculated values the lab reports, such as LDL calculated, non-HDL cholesterol, eGFR and ratios.
4. Include non-numeric results (`Negative`, `Not detected`) as written.
5. Do not include my name, date of birth, medical record number, account numbers, address or phone number anywhere in the file. Clinician names go only in `ordering_doctor`.
6. Leave out vital signs, imaging, notes and anything that is not a lab result.
7. Sort the rows by `collected`, then by `test`, then by `analyte`.

## Example

These rows are made up and show the format only:

```csv
collected,test,analyte,value,units,ref_range,flag,ordering_doctor,source
2025-03-14,Lipid panel,LDL cholesterol,128,mg/dL,<100,H,Dr. Example,portal
2025-03-14,Lipid panel,HDL cholesterol,52,mg/dL,>=40,,Dr. Example,portal
2025-03-14,Hemoglobin A1c,Hemoglobin A1c,5.6,%,<5.7,,Dr. Example,pdf
2025-03-14,Urinalysis,"Glucose, urine",Negative,,Negative,,Dr. Example,pdf
```

## When you are done

<!-- delivery:csv -->1. Give me the CSV as a downloadable file named `healthsync-labs-YYYY-MM-DD.csv`, with today's date. If you cannot create files, put the whole CSV in one code block so I can save it.
2. Then a short summary: the date range covered, how many collection dates and rows, which sources you used, and a list of anything you skipped or were unsure about (unreadable values, conflicting repeats, results without a date).
3. Check before you hand it over: the header matches exactly, every row has `collected`, `analyte` and `value`, every date is `YYYY-MM-DD`, and no row repeats the same `collected`, `test` and `analyte`.

I will upload the file on the healthsync Upload page. Uploading it again later is safe: rows already stored are skipped.
<!-- /delivery -->
<!-- delivery:mcp -->1. Send the first batch of up to 50 rows to `add_lab_results` with `dry_run` set to true. Read the result: fix every row in `rejected` and check that `renamed_to_standard` looks right. Nothing is saved on a dry run.
2. Then send all the rows for real, in batches of up to 200, with `dry_run` false. Fix and resend any rejected rows.
3. Finish with a short summary: the date range covered, how many collection dates and rows were added, how many were already stored, which sources you used, and anything you skipped or were unsure about (unreadable values, conflicting repeats, results without a date).

Sending the same rows again later is safe: results already stored are skipped.
<!-- /delivery -->
