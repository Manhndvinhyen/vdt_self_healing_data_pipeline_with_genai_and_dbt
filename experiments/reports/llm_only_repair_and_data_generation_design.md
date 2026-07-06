# Thiết kế giữ nguyên sửa lỗi bằng LLM và nâng cấp data/fault generation

Tài liệu này thay thế hướng hybrid rule-based repair. Mục tiêu mới là:

- Giữ nguyên định hướng chính: lỗi được sửa bằng LLM trong `llm_patch_pipeline.py`.
- Không thêm tầng rule-based fixer tự sửa trước LLM.
- Chỉ dùng rule/deterministic logic cho các việc an toàn: sinh lỗi benchmark, phân tích lỗi, chọn repair unit, kiểm tra patch safety và validation.
- Nâng cấp phần sinh dữ liệu và sinh lỗi để dữ liệu đa dạng hơn, lỗi thực tế hơn, benchmark tốt hơn.

## 1. Hiện trạng sửa lỗi hiện tại

Luồng active hiện tại là:

```text
dbt fail
    -> thu thập artifact lỗi
    -> tạo failure_context.json
    -> phân tích DAG và lập repair_plan.json
    -> chọn selected_repair_unit.json
    -> gọi LLM sinh patch
    -> kiểm tra patch safety
    -> apply patch trong workspace cô lập
    -> chạy dbt validation
```

Trong luồng này, rule-based logic chỉ đóng vai trò hỗ trợ:

| Phần | Có rule/deterministic không? | Vai trò |
|---|---|---|
| Sinh lỗi benchmark | Có | Tạo dữ liệu lỗi có kiểm soát. |
| Phân tích dbt artifact | Có | Đọc `run_results.json`, `manifest.json`, `dbt.log`. |
| DAG-aware repair planning | Có | Chọn repair unit và suppress downstream symptoms. |
| Patch safety | Có | Chặn patch vào file/vùng không an toàn. |
| Validation | Có | Chạy dbt thật để xác nhận patch. |
| Sinh bản sửa | Không, dùng LLM | LLM tạo structured edits hoặc unified diff. |

Do đó hướng thiết kế tiếp theo vẫn giữ:

```text
LLM là thành phần duy nhất sinh bản sửa code/config/logic.
```

Không xây thêm rule-based fixer tự động sửa lỗi.

## 2. Vấn đề hiện tại của data/fault generation

`generate_faulty_batch.py` hiện vừa sinh dữ liệu nền vừa inject lỗi trong cùng một script.

Dữ liệu nền được sinh bằng rule đơn giản:

- Customer id tuần tự.
- Tên lấy random từ danh sách nhỏ.
- Order trỏ tới customer random hợp lệ.
- Payment trỏ tới order random hợp lệ.
- Status/payment method lấy từ danh sách hợp lệ.

Sau đó lỗi được inject bằng các `fault_type` biết trước:

- `null_customer_id`
- `duplicate_customer_id`
- `duplicate_order_id`
- `invalid_order_status`
- `broken_order_customer_relationship`
- `duplicate_payment_id`
- `invalid_payment_method`

Hạn chế:

- Dữ liệu nền chưa đa dạng, dễ lặp pattern.
- Lỗi chủ yếu là data quality cơ bản.
- Chưa có nhiều lỗi schema, ingestion, dbt model/config.
- Benchmark có thể đánh giá tốt các lỗi đã định nghĩa, nhưng chưa đủ để kiểm tra khả năng tổng quát của LLM với lỗi thực tế rộng hơn.

## 3. Nguyên tắc nâng cấp

Nâng cấp nên tập trung vào data/fault generation và benchmark, không thay đổi bản chất repair bằng LLM.

Nguyên tắc:

1. Tách sinh dữ liệu sạch khỏi inject lỗi.
2. Tạo dữ liệu nền đa dạng hơn, có quan hệ nghiệp vụ hợp lệ trước khi inject lỗi.
3. Mở rộng fault taxonomy để bao phủ nhiều lỗi thực tế của dbt pipeline.
4. Vẫn ghi `fault_spec.json` và `fault_manifest.json` làm ground truth.
5. Không đưa ground truth vào prompt LLM.
6. LLM chỉ nhìn thấy lỗi qua dbt artifacts và `failure_context.json`.
7. Validation bằng dbt thật vẫn là tiêu chuẩn chấp nhận patch.

## 4. Kiến trúc data generator v2

Thay vì một script làm tất cả, tách thành bốn lớp:

```text
base_data_generator
    -> sinh dữ liệu sạch, đa dạng, relationship hợp lệ

batch_sampler
    -> lấy mẫu từ base pool hoặc sinh batch mới theo seed

fault_injector
    -> inject lỗi theo profile/taxonomy

manifest_writer
    -> ghi fault_spec.json và fault_manifest.json
```

Luồng đề xuất:

```text
domain_config.yml
    -> base_data_generator
    -> data/base_pool/
    -> batch_sampler
    -> clean incoming batch
    -> fault_injector
    -> data/incoming_batches/<batch_id>/
    -> experiments/generated_faults/<batch_id>/
```

## 5. Base data generation

### 5.1. Base pool

Tạo một base pool lớn hơn để giảm lặp dữ liệu:

```text
data/base_pool/
    customers_pool.csv
    orders_pool.csv
    payments_pool.csv
```

Có thể mở rộng thêm nếu muốn bài toán thực tế hơn:

```text
products_pool.csv
order_items_pool.csv
stores_pool.csv
promotions_pool.csv
```

### 5.2. Nguồn sinh dữ liệu nền

Nên kết hợp nhiều nguồn:

| Nguồn | Vai trò |
|---|---|
| Rule/Faker-based generator | Sinh dữ liệu lớn, rẻ, deterministic, dễ tái lập. |
| LLM-generated templates | Tạo pattern nghiệp vụ đa dạng hơn, ví dụ nhóm tên, hành vi mua hàng, trạng thái đơn hàng. |
| Dữ liệu thật đã ẩn danh | Nếu có, tăng độ sát thực tế. |

Khuyến nghị thực tế:

- Không nên gọi LLM để sinh từng batch ở mọi run vì tốn chi phí và khó tái lập.
- Nên gọi LLM để tạo hoặc bổ sung **template/pool mẫu**.
- Sau đó dùng sampler deterministic để lấy mẫu từ pool theo `seed`.

Ví dụ:

```text
LLM tạo 5.000 customer profile mẫu
Faker/rule tạo 100.000 transaction rows
Sampler lấy một phần theo seed cho mỗi batch
Fault injector inject lỗi sau cùng
```

## 6. Batch sampler

Batch sampler tạo batch sạch trước khi inject lỗi.

Input ví dụ:

```yaml
batch_id: generated_001
seed: 12345
sample_size:
  customers: 500
  orders: 2000
  payments: 2500
time_window:
  start: 2024-01-01
  end: 2024-03-31
distribution:
  repeat_customers: high
  returned_rate: 0.08
  multi_payment_rate: 0.15
  coupon_usage_rate: 0.20
```

Sampler cần đảm bảo:

- Order luôn trỏ tới customer tồn tại.
- Payment luôn trỏ tới order tồn tại.
- Trạng thái order nằm trong accepted values.
- Payment method nằm trong accepted values.
- Header CSV đúng với schema kỳ vọng.
- Dữ liệu sạch ban đầu pass dbt trước khi inject lỗi.

Sau đó fault injector mới làm hỏng dữ liệu.

## 7. Fault injector v2

Fault injector nhận clean batch và fault config, rồi tạo faulty batch.

Input ví dụ:

```yaml
fault_profile: mixed_realistic
fault_budget:
  max_faults: 8
  max_faulty_rows_percent: 3
fault_groups:
  data_quality: 4
  relationship: 2
  schema: 1
  ingestion: 1
severity_mix:
  low: 0.4
  medium: 0.4
  high: 0.2
```

Output:

```text
data/incoming_batches/<batch_id>/
    raw_customers.csv
    raw_orders.csv
    raw_payments.csv

experiments/generated_faults/<batch_id>/
    fault_spec.json
    fault_manifest.json
```

## 8. Fault taxonomy nên mở rộng

### 8.1. Data quality faults

| Fault | Ví dụ |
|---|---|
| Null key | `customer_id` rỗng. |
| Duplicate key | Hai order có cùng `order_id`. |
| Invalid enum | `status = bad_status`. |
| Outlier value | `amount` âm hoặc quá lớn. |
| Malformed date | `order_date = 31/31/2024`. |
| Whitespace/case noise | `status = " Completed "` hoặc `COMPLETED`. |

### 8.2. Relationship faults

| Fault | Ví dụ |
|---|---|
| Orphan order | `order.user_id` không tồn tại trong customers. |
| Orphan payment | `payment.order_id` không tồn tại trong orders. |
| Broken chain | Customer/order/payment lệch theo nhiều tầng. |
| Late arriving parent | Order đến trước customer tương ứng. |

### 8.3. Schema faults

| Fault | Ví dụ |
|---|---|
| Missing column | CSV thiếu `order_date`. |
| Renamed column | `user_id` đổi thành `customer_id`. |
| Extra column | CSV có thêm cột chưa được model dùng. |
| Type mismatch | `amount` chuyển thành string có ký hiệu tiền. |
| Header case mismatch | `Order_ID` thay vì `order_id`. |

### 8.4. Ingestion faults

| Fault | Ví dụ |
|---|---|
| Missing file | Batch thiếu `raw_payments.csv`. |
| Wrong delimiter | CSV dùng `;` thay vì `,`. |
| Malformed CSV | Quote lỗi, dòng bị lệch cột. |
| Partial batch | Chỉ có một phần file được gửi. |
| Duplicate file rows | File bị append trùng batch cũ. |

### 8.5. dbt model/config faults

Nhóm này không inject vào data CSV mà inject vào workspace/project copy.

| Fault | Ví dụ |
|---|---|
| Wrong `ref()` | Model ref tới tên không tồn tại. |
| Wrong `source()` | Source/table sai tên. |
| Missing selected column | SQL select cột không tồn tại. |
| Wrong join key | Join order với customer bằng sai cột. |
| YAML syntax/config error | `schema.yml` sai cấu trúc. |

Nhóm này giúp benchmark khả năng LLM sửa lỗi code/dbt, không chỉ lỗi dữ liệu.

## 9. Known và unknown fault mode

Để vừa có benchmark kiểm soát vừa kiểm tra khả năng tổng quát của LLM, nên có hai mode.

### 9.1. Known fault mode

Inject lỗi từ taxonomy đã định nghĩa.

Ưu điểm:

- Có ground truth rõ.
- Dễ đo success rate theo fault type.
- Dễ tái lập bằng `seed`.

### 9.2. Unknown fault mode

Inject biến đổi bán-ngẫu nhiên nhưng vẫn ghi manifest.

Ví dụ:

- Random rename một column.
- Random đổi format ngày.
- Random đổi delimiter.
- Random xóa một cột không báo trước.
- Random thay đổi type của amount.
- Random làm hỏng một `ref()` trong SQL.

Ưu điểm:

- Đo khả năng tổng quát của LLM.
- Tránh benchmark chỉ xoay quanh vài lỗi biết trước.
- Phù hợp hơn với tình huống production.

Điểm quan trọng: unknown mode vẫn phải ghi manifest để đánh giá sau chạy, nhưng không đưa manifest vào LLM.

## 10. Cách lỗi được thêm vào batch trong thiết kế mới

Vẫn theo nguyên tắc hiện tại:

```text
clean batch
    -> chọn fault type
    -> chọn target file/column/row theo seed
    -> sửa giá trị hoặc cấu trúc file
    -> ghi faulty batch
    -> ghi manifest
```

Ví dụ data value fault:

```text
raw_orders.csv sạch:
id,user_id,order_date,status
1,10,2024-01-01,completed

inject invalid_enum:
id,user_id,order_date,status
1,10,2024-01-01,bad_status
```

Ví dụ schema fault:

```text
raw_orders.csv sạch:
id,user_id,order_date,status

inject renamed_column:
id,customer_id,order_date,status
```

Ví dụ ingestion fault:

```text
raw_payments.csv tồn tại trong clean batch

inject missing_file:
raw_payments.csv bị xóa khỏi incoming batch
```

Ví dụ dbt model fault:

```text
models/staging/stg_orders.sql sạch:
from {{ ref('raw_orders') }}

inject wrong_ref:
from {{ ref('raw_order') }}
```

## 11. Luồng repair vẫn giữ bằng LLM

Sau khi faulty batch được tạo, luồng vẫn là:

```text
data/incoming_batches/<batch_id>
    -> ingest sang data/working_raw
    -> sync sang seeds
    -> dbt seed --full-refresh
    -> dbt build
```

Nếu pass:

```text
Không gọi LLM
Ghi summary
```

Nếu fail:

```text
dbt artifacts + logs
    -> failure_context.json
    -> DAG-aware repair planning
    -> selected_repair_unit.json
    -> LLM sinh patch
    -> patch safety
    -> apply trong workspace
    -> dbt validation
```

Không thêm rule-based fixer vào luồng này.

## 12. Manifest v2 nên chứa gì

`fault_manifest.json` nên giàu thông tin hơn hiện tại để đánh giá tốt hơn:

```json
{
  "batch_id": "generated_001",
  "seed": 12345,
  "profile": "mixed_realistic",
  "faults": [
    {
      "fault_id": "F001",
      "fault_group": "schema",
      "fault_type": "renamed_column",
      "target": {
        "file": "raw_orders.csv",
        "column_before": "user_id",
        "column_after": "customer_id"
      },
      "expected_failure_surface": "dbt seed/build",
      "expected_dbt_node": "stg_orders",
      "repair_policy": "llm_patch",
      "llm_visibility": "hidden"
    }
  ]
}
```

Các trường nên có:

- `fault_group`
- `fault_type`
- `target_file`
- `target_column`
- `affected_rows`
- `original_value`
- `injected_value`
- `expected_failure_surface`
- `expected_dbt_node`
- `repair_policy`
- `severity`
- `llm_visibility`

## 13. Roadmap triển khai

### Phase 1: Refactor generator hiện tại

Tách file hiện tại thành:

```text
experiments/data_generation/base_generator.py
experiments/data_generation/batch_sampler.py
experiments/data_generation/fault_injector.py
experiments/data_generation/manifest_writer.py
experiments/data_generation/profiles/*.yml
```

Giữ CLI tương thích:

```text
generate_faulty_batch.py
    --batch-id
    --seed
    --fault-profile
```

nhưng bên trong gọi kiến trúc mới.

### Phase 2: Mở rộng base data

- Tạo `data/base_pool`.
- Dùng Faker/rule-based để sinh nhiều customer/order/payment hơn.
- Có thể dùng LLM để tạo template dữ liệu mẫu đa dạng.
- Batch sampler lấy mẫu từ pool theo seed.

### Phase 3: Mở rộng fault taxonomy

Ưu tiên thêm:

1. Malformed date.
2. Negative/outlier amount.
3. Missing column.
4. Renamed column.
5. Wrong delimiter.
6. Missing file.
7. Wrong `ref()`.
8. Wrong join key.

### Phase 4: Unknown fault mode

Thêm mode:

```text
--fault-profile unknown_mixed
```

Mode này random chọn biến đổi từ nhiều nhóm lỗi, vẫn ghi manifest đầy đủ.

### Phase 5: Benchmark report

Tổng hợp kết quả theo:

- fault group;
- fault type;
- success/fail;
- số iteration LLM;
- số file LLM sửa;
- validation target;
- regression sau full build;
- thời gian và chi phí.

## 14. Kết luận

Hướng mới giữ nguyên triết lý của dự án:

```text
LLM là thành phần sinh bản sửa.
Pipeline deterministic chỉ kiểm soát context, phạm vi, safety và validation.
```

Điểm cần nâng cấp không phải thêm rule-based fixer, mà là:

- sinh dữ liệu nền đa dạng hơn;
- inject lỗi rộng và thực tế hơn;
- có known/unknown fault modes;
- benchmark rõ ràng hơn;
- vẫn đảm bảo LLM không nhìn thấy ground truth.
