# Kiến trúc và luồng thực thi thực tế của dự án

Tài liệu này mô tả kiến trúc hiện tại của dự án `jaffle_shop_duckdb` để phục vụ việc vẽ lại sơ đồ kiến trúc/luồng thực thi. Nội dung tập trung vào trạng thái hiện có trong code, không mô tả theo hướng ý tưởng mở rộng.

## 1. Mục tiêu của hệ thống

Dự án xây dựng một nguyên mẫu self-healing cho pipeline dbt chạy trên DuckDB. Hệ thống có thể:

- Sinh batch dữ liệu lỗi có kiểm soát.
- Nạp batch vào vùng dữ liệu làm việc và đồng bộ sang dbt seeds.
- Chạy dbt để phát hiện lỗi.
- Khi dbt fail, tạo ngữ cảnh lỗi từ artifact thật của dbt.
- Lập kế hoạch sửa lỗi dựa trên DAG và chọn một `repair unit`.
- Gọi LLM để sinh bản vá trong phạm vi được giới hạn.
- Áp dụng patch trong workspace cô lập, không sửa source repository gốc.
- Chạy dbt validation để quyết định patch có thành công hay không.
- Ghi lại toàn bộ artifact phục vụ truy vết và đánh giá.

## 2. Các khối kiến trúc chính

| Khối | File/thư mục đại diện | Vai trò thực tế |
|---|---|---|
| dbt project | `models/`, `seeds/`, `dbt_project.yml`, `profiles.yml` | Project dbt cần được build, validate và sửa lỗi khi thất bại. |
| Dữ liệu batch đầu vào | `data/incoming_batches/<batch_id>/` | Nơi chứa CSV được sinh ngẫu nhiên hoặc chuẩn bị sẵn: `raw_customers.csv`, `raw_orders.csv`, `raw_payments.csv`. |
| Vùng raw làm việc | `data/working_raw/` | Vùng trung gian nhận dữ liệu từ batch trước khi đồng bộ sang `seeds/`. |
| Fault generator | `experiments/fault_generator/generate_faulty_batch.py` | Sinh dữ liệu lỗi có kiểm soát, tạo `fault_spec.json` và `fault_manifest.json`. |
| Ingestion scripts | `scripts/ingestion/reset_working_raw.ps1`, `scripts/ingestion/ingest_batch.ps1` | Reset vùng working raw và ingest batch theo `batch_id`. |
| Self-healing pipeline | `experiments/agent/llm_patch_pipeline.py` | Thành phần điều phối chính: tạo workspace, chạy dbt, phân tích lỗi, gọi LLM, apply patch, validate. |
| PowerShell wrappers | `experiments/scripts/*.ps1` | Lớp tiện ích để gọi pipeline ở các chế độ khác nhau. |
| Airflow DAG template | `experiments/airflow/dags/dbt_generated_fault_self_healing_dag.py` | Template Airflow một task, gọi PowerShell để sinh batch và chạy self-healing. |
| Run reports | `experiments/runs/<run_id>/` | Lưu artifact của từng lần chạy: context, plan, response, patch, validation, summary. |
| Run workspace | `experiments/workspaces/<run_id>/` | Bản copy cô lập của project; mọi patch do LLM sinh ra chỉ áp dụng tại đây. |

## 3. Vai trò của `fault_spec.json` và `fault_manifest.json`

Hai file này được tạo bởi `generate_faulty_batch.py`.

| File | Vai trò | Có đưa vào prompt LLM không? |
|---|---|---|
| `fault_spec.json` | Mô tả cấu hình sinh lỗi: `batch_id`, `seed`, `fault_profile`, danh sách `fault_types`, số dòng dữ liệu. | Không |
| `fault_manifest.json` | Ground truth lỗi thực tế đã inject: loại lỗi, file, cột, dòng bị sửa, giá trị gốc, giá trị lỗi, expected failure. | Không |

Trong code generator có trường:

```json
"llm_visibility": "Do not include this manifest or fault_spec in failure_context.json or LLM prompts."
```

Ý nghĩa khi vẽ sơ đồ:

- `fault_spec.json` và `fault_manifest.json` chỉ đi sang nhánh đánh giá/benchmark.
- Không vẽ mũi tên từ hai file này vào LLM.
- Nếu cần vẽ, dùng mũi tên nét đứt từ `fault_manifest.json` tới `Evaluation / Benchmark`, kèm chú thích: `ground truth, không đưa vào prompt LLM`.

## 4. Các chế độ chạy hiện có

`llm_patch_pipeline.py` hỗ trợ bốn mode chính:

| Mode CLI | Mode nội bộ | Mục đích |
|---|---|---|
| `auto-dbt` | `auto_dbt_repair` | Chạy một lệnh dbt do người dùng truyền vào. Nếu lệnh fail thì kích hoạt repair loop. |
| `scenario` | `scenario_fault_injection` | Apply một scenario lỗi có sẵn trong `experiments/scenarios/<scenario_id>`. |
| `scenario-all` | `scenario_fault_injection_all` | Apply tất cả scenario có sẵn trong một isolated run. |
| `batch` | `batch_ingestion_simulation` | Ingest một batch theo `batch_id`, chạy dbt và repair nếu fail. |

Script `run_generated_fault_batch.ps1` không phải mode riêng trong `llm_patch_pipeline.py`. Nó là wrapper gồm hai bước:

1. Gọi `generate_faulty_batch.py` để sinh batch.
2. Gọi `llm_patch_pipeline.py batch --batch-id <BatchId>`.

## 5. Luồng thực thi generated fault batch

Đây là luồng quan trọng nhất nếu vẽ kiến trúc tổng thể hiện tại.

### 5.1. Entry point từ PowerShell

File:

```text
experiments/scripts/run_generated_fault_batch.ps1
```

Input:

- `BatchId`
- `Seed`
- `FaultProfile`
- `FaultTypes` optional
- `MaxIterations`

Luồng:

```text
run_generated_fault_batch.ps1
    -> generate_faulty_batch.py
    -> llm_patch_pipeline.py batch --batch-id <BatchId>
```

### 5.2. Sinh dữ liệu lỗi

File:

```text
experiments/fault_generator/generate_faulty_batch.py
```

Output dữ liệu:

```text
data/incoming_batches/<batch_id>/
    raw_customers.csv
    raw_orders.csv
    raw_payments.csv
```

Output benchmark:

```text
experiments/generated_faults/<batch_id>/
    fault_spec.json
    fault_manifest.json
```

Các nhóm lỗi hiện có gồm:

- `null_customer_id`
- `duplicate_customer_id`
- `duplicate_order_id`
- `invalid_order_status`
- `broken_order_customer_relationship`
- `duplicate_payment_id`
- `invalid_payment_method`

Các lỗi này ánh xạ tới các nhóm dbt test như `not_null`, `unique`, `accepted_values`, `relationships`.

### 5.3. Tạo run và workspace cô lập

File điều phối:

```text
experiments/agent/llm_patch_pipeline.py
```

Khi chạy pipeline:

1. Tạo `run_id`.
2. Tạo report dir:

```text
experiments/runs/<run_id>/
```

3. Tạo workspace:

```text
experiments/workspaces/<run_id>/
```

4. Copy project gốc vào workspace.
5. Mọi lệnh dbt, ingestion, patch đều chạy trong workspace.

Điểm cần thể hiện rõ khi vẽ:

```text
Source repository gốc
    -> copy
Workspace cô lập
    -> patch ở đây
```

Không vẽ LLM patch trực tiếp vào source repository gốc.

## 6. Luồng batch ingestion trước khi gọi LLM

Khi mode là `batch_ingestion_simulation`, pipeline gọi:

```text
scripts/ingestion/reset_working_raw.ps1
scripts/ingestion/ingest_batch.ps1 -BatchId <batch_id>
```

Sau đó pipeline đồng bộ:

```text
data/working_raw/
    -> seeds/
```

Rồi chạy dbt để nạp và kiểm thử dữ liệu:

```text
dbt seed --full-refresh
dbt build
```

Nếu dbt pass ngay từ đầu:

- Không gọi LLM.
- Ghi artifact no-op.
- `validation_success = true`.

Nếu dbt fail:

- Bắt đầu repair loop.

## 7. Repair loop khi dbt fail

Repair loop chạy tối đa `MaxIterations`.

Mỗi iteration gồm các bước sau.

### 7.1. Thu thập artifact lỗi

Pipeline copy/đọc các artifact từ workspace:

```text
target/run_results.json
target/manifest.json
logs/dbt.log
command output
```

Từ đó tạo:

```text
experiments/runs/<run_id>/failure_context.json
experiments/runs/<run_id>/iteration_<n>_failure_context.json
```

`failure_context.json` là thông tin LLM được phép thấy. Nó được xây từ lỗi quan sát được, không chứa `fault_spec.json` hoặc `fault_manifest.json`.

### 7.2. Phân tích lỗi và lập kế hoạch sửa

Pipeline tạo các artifact:

```text
diagnosis.json
dependency_impact.json
suppressed_symptoms.json
repair_plan.json
selected_repair_unit.json
project_status_summary.json
```

Vai trò:

| Artifact | Vai trò |
|---|---|
| `diagnosis.json` | Tóm tắt lỗi quan sát được và phân loại lỗi. |
| `dependency_impact.json` | Phân tích upstream/downstream từ `manifest.json`. |
| `suppressed_symptoms.json` | Ghi các lỗi downstream có thể chỉ là triệu chứng. |
| `repair_plan.json` | Danh sách repair units và thứ tự ưu tiên sửa. |
| `selected_repair_unit.json` | Repair unit đang được chọn để gửi cho LLM. |

Điểm quan trọng:

- LLM không tự chọn toàn bộ phạm vi sửa.
- Pipeline chọn `selected_repair_unit` trước.
- LLM chỉ sửa phần đang active.

## 8. Cách LLM được gọi

Prompt gửi cho LLM được xây từ:

- `failure_context.json`
- `selected_repair_unit`
- Nội dung file được phép sửa.
- Một số file read-only liên quan.
- Feedback validation nếu đây không phải iteration đầu.

Các ràng buộc trong prompt:

- Chỉ dùng thông tin trong `failure_context`.
- Không yêu cầu full manifest, full logs hoặc full project.
- Chỉ sửa active repair unit.
- Không remove/weaken tests.
- Không hard-code fake values.
- Không sửa secrets.
- Không patch trực tiếp `data/incoming_batches`.

Đầu ra mong muốn từ LLM:

- Giải thích root cause.
- Structured edits nếu có thể.
- Hoặc unified diff patch.
- Giả định/rủi ro.
- Validation plan đề xuất.

## 9. Apply patch

Pipeline ưu tiên:

1. `apply_structured_edits_to_workspace()`
2. Nếu không có structured edits hợp lệ, dùng unified diff:

```text
generated_patch.diff
iteration_<n>_generated_patch.diff
```

Trước khi apply unified diff, pipeline kiểm tra patch safety:

```text
patch_safety_result.json
```

Một số rule an toàn:

- Không sửa `data/incoming_batches`.
- Không sửa vùng nhạy cảm như secrets/profile theo hướng không an toàn.
- File patch phải nằm trong phạm vi workspace.
- Patch chỉ áp dụng trong:

```text
experiments/workspaces/<run_id>/
```

Artifact sau apply:

```text
applied_patch.diff
iteration_<n>_structured_edit_result.json
```

Tùy trường hợp, có thể có structured edit result hoặc patch diff.

## 10. Validation sau patch

Sau khi apply patch, pipeline chạy validation thật bằng dbt.

Với batch ingestion:

```text
reset_working_raw.ps1
ingest_batch.ps1 -BatchId <batch_id>
sync working_raw -> seeds
dbt seed --full-refresh
dbt build
```

Với lỗi config:

```text
dbt debug
dbt parse
dbt compile
```

Với lỗi model/test thông thường:

```text
dbt parse
dbt compile --select <failing_node>
dbt build --select <failing_node>+
```

Nếu cần, pipeline fallback sang full compile/build.

Kết quả ghi vào:

```text
validation_result.json
iteration_<n>_validation_result.json
```

Nếu validation pass:

- Dừng loop.
- Ghi `final_summary.md`.

Nếu validation fail:

- Ghi feedback.
- Tạo lại `failure_context` với prefix `validation_`.
- Chạy iteration tiếp theo nếu chưa hết `MaxIterations`.

## 11. Airflow hiện tại hoạt động như thế nào

File:

```text
experiments/airflow/dags/dbt_generated_fault_self_healing_dag.py
```

Hiện tại đây là DAG template, không phải DAG production nhiều task.

DAG gồm một task:

```text
generate_batch_and_run_self_healing
```

Task này là `BashOperator`, gọi:

```text
powershell -ExecutionPolicy Bypass -File \
  experiments/scripts/run_generated_fault_batch.ps1 \
  -BatchId "{{ params.batch_id }}" \
  -Seed {{ params.seed }} \
  -FaultProfile "{{ params.fault_profile }}" \
  -MaxIterations {{ params.max_iterations }}
```

Tham số DAG:

- `batch_id`
- `seed`
- `fault_profile`
- `max_iterations`

Điểm cần vẽ đúng:

- Airflow chỉ là entrypoint/orchestrator.
- Airflow không trực tiếp chạy LLM.
- Airflow gọi PowerShell wrapper.
- PowerShell wrapper gọi Python generator và Python repair pipeline.

## 12. Luồng dữ liệu và điều khiển nên vẽ

Sơ đồ nên tách hai loại mũi tên:

- Mũi tên liền: luồng thực thi/dữ liệu thật.
- Mũi tên nét đứt: artifact đánh giá/benchmark, không đưa vào LLM.

### 12.1. Luồng chính nên vẽ

```text
Airflow DAG template
    -> run_generated_fault_batch.ps1
    -> generate_faulty_batch.py
    -> data/incoming_batches/<batch_id>
    -> llm_patch_pipeline.py batch
    -> experiments/workspaces/<run_id>
    -> reset_working_raw.ps1 / ingest_batch.ps1
    -> data/working_raw
    -> seeds
    -> dbt seed --full-refresh
    -> dbt build
```

Nếu dbt pass:

```text
dbt build pass
    -> experiments/runs/<run_id>/final_summary.md
```

Nếu dbt fail:

```text
dbt build fail
    -> run_results.json + manifest.json + dbt.log
    -> failure_context.json
    -> diagnosis / dependency_impact / suppressed_symptoms
    -> repair_plan.json
    -> selected_repair_unit.json
    -> LLM
    -> structured edits hoặc generated_patch.diff
    -> patch_safety_result.json
    -> apply patch vào workspace
    -> dbt validation
```

Nếu validation fail:

```text
validation fail
    -> validation feedback
    -> failure_context iteration tiếp theo
    -> LLM iteration tiếp theo
```

Nếu validation pass:

```text
validation pass
    -> validation_result.json
    -> final_summary.md
```

### 12.2. Nhánh benchmark nên vẽ riêng

```text
generate_faulty_batch.py
    -> fault_spec.json
    -> fault_manifest.json
    --dashed--> evaluation / benchmark
```

Không nối nhánh này vào:

```text
failure_context.json
LLM
selected_repair_unit
```

## 13. Mermaid tham khảo để tự vẽ lại

```mermaid
flowchart LR
    A[Airflow DAG template] --> B[run_generated_fault_batch.ps1]
    B --> C[generate_faulty_batch.py]
    C --> D[data/incoming_batches/<batch_id>]
    C -. benchmark only .-> G1[fault_spec.json]
    C -. benchmark only .-> G2[fault_manifest.json]

    B --> E[llm_patch_pipeline.py batch]
    E --> W[experiments/workspaces/<run_id>]
    E --> R[experiments/runs/<run_id>]

    D --> I[reset + ingest batch]
    I --> WR[data/working_raw]
    WR --> S[seeds]
    S --> DBT1[dbt seed --full-refresh]
    DBT1 --> DBT2[dbt build]

    DBT2 -->|pass| FS[final_summary.md]
    DBT2 -->|fail| ART[run_results + manifest + dbt.log]
    ART --> FC[failure_context.json]
    FC --> PLAN[diagnosis + dependency impact + repair plan]
    PLAN --> UNIT[selected_repair_unit.json]
    UNIT --> LLM[LLM patching]
    LLM --> PATCH[structured edits or generated_patch.diff]
    PATCH --> SAFE[patch_safety_result.json]
    SAFE --> APPLY[apply patch in workspace]
    APPLY --> VAL[dbt validation]
    VAL -->|pass| FS
    VAL -->|fail| FB[validation feedback]
    FB --> FC

    G1 -. post-run evaluation only .-> R
    G2 -. post-run evaluation only .-> R
```

## 14. Những điểm dễ vẽ sai

1. Không vẽ LLM nhận `fault_manifest.json`.
   - File này là đáp án ground truth, chỉ dùng đánh giá sau chạy.

2. Không vẽ LLM sửa source repository gốc.
   - LLM patch chỉ áp dụng trong `experiments/workspaces/<run_id>`.

3. Không vẽ Airflow gọi LLM trực tiếp.
   - Airflow gọi PowerShell wrapper.
   - PowerShell wrapper gọi Python scripts.

4. Không vẽ generator trực tiếp sửa dbt project.
   - Generator chỉ tạo CSV batch và fault JSON.

5. Không vẽ repair loop là một bước LLM duy nhất.
   - Thực tế gồm: context -> plan -> selected unit -> LLM -> safety -> apply -> validation -> feedback loop.

6. Không vẽ `fault_spec.json`/`fault_manifest.json` là input của `failure_context.json`.
   - `failure_context.json` được xây từ dbt artifacts, log, command output và các file liên quan trong workspace.

7. Airflow hiện là template một task.
   - Nếu vẽ nhiều task Airflow như generate, ingest, dbt, repair, publish thì phải ghi rõ đó là hướng mở rộng, không phải hiện trạng.

## 15. Gợi ý bố cục hình vẽ

Nên chia hình thành bốn vùng:

1. **Orchestration / Entry**
   - Airflow DAG template
   - PowerShell wrapper

2. **Data generation and dbt execution**
   - Fault generator
   - Incoming batch
   - Ingestion
   - Working raw
   - Seeds
   - dbt + DuckDB

3. **LLM self-healing loop**
   - Failure context
   - DAG-aware diagnosis
   - Repair plan
   - Selected repair unit
   - LLM patching
   - Patch safety
   - Apply patch in workspace
   - Validation feedback loop

4. **Artifacts and evaluation**
   - Runs directory
   - Validation result
   - Final summary
   - Fault spec/manifest as benchmark-only ground truth

Nếu hình dành cho bài báo, nên nhấn mạnh vùng số 3 bằng khung lớn hơn vì đóng góp chính của dự án là cơ chế LLM self-healing có kiểm soát.
