# DAG và Repair Unit trong luồng self-healing

Tài liệu này giải thích ngắn gọn cách hệ thống hiện tại lấy dữ liệu, phân tích DAG, chọn repair unit, và vì sao nó không phải là một bước random sinh dữ liệu mới theo nghĩa tổng quát.

## 1. Có random generate dữ liệu mới không?

Không có một bước chung kiểu “random từ raw gốc để sinh ra một tập dữ liệu mới” trong luồng repair hiện tại.

Hệ thống đang làm theo hai kiểu chính:

1. Scenario fault injection
   - Copy project vào workspace cô lập.
   - Áp fault có chủ đích bằng script trong `experiments/scenarios/<scenario_id>/apply.ps1`.
   - Chạy dbt trên workspace đó.

2. Batch ingestion simulation
   - Reset `data/working_raw/` trong workspace.
   - Copy đúng batch được chọn từ `data/incoming_batches/<batch_id>/` vào `data/working_raw/`.
   - Sync `data/working_raw/` sang `seeds/` vì repo này dùng seed-backed raw data.
   - Chạy `dbt debug/parse/compile/seed/build`.

Nói ngắn gọn:

- Không có bước sinh data ngẫu nhiên kiểu tạo một dataset synthetic mới mỗi run.
- Có bước đưa data vào workspace để test, nhưng data đó là batch được chọn hoặc dữ liệu gốc đã có sẵn.
- Fault được chèn bằng scenario script hoặc bằng batch lỗi có sẵn, không phải bằng random generator tổng quát.

Ví dụ:

- `batch_002_null_customer_id`: batch đã chứa lỗi null ở cột customer id.
- `batch_003_duplicate_order_id`: batch đã chứa lỗi duplicate order id.
- `T01_wrong_ref_model`: fault là sửa sai `ref()` trong model, không phải data fault.

## 2. Đơn vị lựa chọn là model hay lỗi?

Đơn vị chọn không phải chỉ là model, cũng không phải chỉ là lỗi. Nó là một **repair unit**.

Repair unit là một cụm sửa chữa tối thiểu mà hệ thống tin rằng LLM nên xử lý trong một vòng.

Một repair unit thường được tạo từ:

- một hoặc vài dbt node lỗi
- các file có khả năng cần sửa
- quan hệ DAG upstream/downstream liên quan
- loại lỗi tương đồng

Vì vậy, unit là “phạm vi sửa” chứ không phải chỉ là “1 model = 1 unit” hay “1 lỗi = 1 unit”.

Ví dụ:

- Với lỗi `T01_wrong_ref_model`, unit thường sẽ xoay quanh `models/orders.sql` vì đó là file gốc của node lỗi.
- Với lỗi YAML như `C05_malformed_schema_yml`, unit thường xoay quanh `models/staging/schema.yml`.
- Với lỗi dữ liệu như `D01_null_customer_id`, unit có thể là `models/staging/stg_customers.sql` và/hoặc `models/staging/schema.yml`, tùy ground truth và context.

## 3. DAG được xét như thế nào?

Hệ thống không tự dựng DAG bằng phỏng đoán ngoài manifest. Nó lấy DAG từ manifest dbt và run result.

Các nguồn chính là:

- `manifest.json`
- `run_results.json`
- `dbt.log`

Trong pipeline hiện tại, mỗi failure được gắn với:

- `unique_id`
- `depends_on.nodes`
- `refs`
- `sources`
- `attached_tests`
- `upstream_1hop`
- `downstream_1hop`

Từ đó hệ thống làm hai việc:

1. Xác định node nào đang lỗi.
2. So sánh node lỗi với các node lỗi khác để xem node nào có vẻ là upstream của node nào.

### Node là gì?

Trong dbt, node là một thực thể trong graph.

Ví dụ:

- model
- seed
- snapshot
- test
- source
- macro

Trong ngữ cảnh repair DAG, node thường quan trọng nhất là:

- model node
- test node gắn với model
- source node khi lỗi nguồn dữ liệu hoặc freshness

### “Gộp theo dbt nodes” nghĩa là gì?

Nghĩa là nếu nhiều error cùng trỏ tới cùng một node dbt, hoặc cùng một cụm node liên quan chặt, thì hệ thống gom chúng vào cùng repair unit.

Ví dụ:

- Một model SQL lỗi có thể kéo theo test fail phía dưới.
- Một lỗi upstream ở staging model có thể làm nhiều downstream model/test fail.

Nếu cứ sửa từng error riêng lẻ thì rất dễ đuổi theo symptom. Nên hệ thống dùng dbt node làm “đơn vị graph” để gom các lỗi có cùng gốc.

## 4. Hệ thống gộp theo những yếu tố nào?

Trong code hiện tại, repair unit được nhóm chủ yếu theo:

1. DAG rank
   - Độ sâu tương đối trong graph.
   - Node upstream thường được ưu tiên hơn node downstream.

2. dbt nodes
   - Tập `unique_id` của node lỗi.
   - Đây là khóa graph chính để biết lỗi thuộc model/test/source nào.

3. file candidates
   - Các file thật sự có khả năng cần sửa.
   - Ví dụ: `models/orders.sql`, `models/staging/schema.yml`, `dbt_project.yml`.

4. failure type
   - Ví dụ: parse/config error, model failure, test failure, ingestion-related failure.

Nói đơn giản, hệ thống ghép như sau:

- cùng node hoặc node liên quan gần nhau
- cùng hướng sửa file tương tự
- cùng loại lỗi
- cùng mức ưu tiên trong DAG

## 5. Vì sao cần DAG rank?

DAG rank giúp quyết định nên sửa cái gì trước.

- Node upstream hỏng có thể làm nhiều node downstream fail theo.
- Nếu sửa downstream trước, kết quả có thể vẫn fail vì upstream chưa đúng.

Vì vậy, repair unit có rank thấp hơn trong DAG thường được ưu tiên trước nếu nó là root-cause candidate.

Ví dụ:

- Nếu `models/staging/stg_orders.sql` sai, thì `models/orders.sql` và các test phía dưới có thể fail dây chuyền.
- Hệ thống sẽ cố sửa node upstream trước, rồi rerun để xem downstream có tự hết lỗi không.

## 6. Nếu một model nằm trong nhiều DAG thì sao?

Một model dbt thật ra chỉ có một vị trí trong graph theo `unique_id`, nhưng nó có thể có nhiều downstream path.

Hệ thống không xác định upstream bằng cách “đếm đường đi thủ công” trên nhiều DAG tách rời. Nó dùng manifest relations:

- `depends_on.nodes` để biết direct parents
- `parent_map` và `child_map` để biết quan hệ graph
- so sánh giữa các failure nodes để xem node nào nằm upstream của node nào

Khi nhiều yếu tố trùng lẫn chéo nhau giữa các file, hệ thống sẽ:

1. Lấy node lỗi chính.
2. Lấy file candidates của node đó.
3. Lấy 1-hop upstream/downstream.
4. Xem có failure khác nào nằm downstream của node này không.
5. Nếu có, node upstream có khả năng là root cause hơn.

Nghĩa là hệ thống không “ghép DAG bằng mắt”, mà ghép bằng manifest graph + failure overlap.

## 7. Parse DAG và repair unit theo luồng nào?

Luồng tư duy đúng là:

1. Đọc failure từ `run_results.json` hoặc `dbt.log`.
2. Map failure về `unique_id` và file gốc.
3. Lấy upstream/downstream 1-hop từ manifest.
4. So sánh giữa các failure để phân biệt root cause và symptom.
5. Gom các failure active thành repair unit dựa trên node, file, DAG rank, failure type.
6. Chọn unit đầu tiên theo ưu tiên để đưa vào `failure_context.json`.
7. Chỉ cho LLM sửa các file nằm trong `files_allowed_to_change`.

## 8. Cơ chế bắt hiện tại có dựa trên dependency và similar error context không?

Đúng.

Hệ thống hiện tại không chỉ nhìn file lỗi riêng lẻ. Nó còn dùng:

- dependency context từ manifest
- 1-hop upstream/downstream
- attached tests
- log excerpt
- similar learned repair knowledge từ HCC memory
- previous repair feedback nếu iteration trước fail

Vì vậy, mục tiêu là làm cho LLM hiểu “file nào là nơi nên sửa” và “file nào chỉ là symptom để đọc tham khảo”.

### Ví dụ ngắn

Giả sử `models/staging/stg_orders.sql` có lỗi schema drift.

Hệ thống có thể đưa vào context:

- file gốc của model đó
- `models/staging/schema.yml` nếu liên quan
- test gắn với model
- upstream source/seed context nếu cần
- batch columns và row counts nếu là batch mode

Nếu downstream model/test fail thêm, chúng có thể bị đánh dấu suppressed symptom để không bị LLM sửa sai chỗ.

## 9. Ví dụ dễ hiểu

### Ví dụ A: wrong ref

- Fault: `T01_wrong_ref_model`
- Node lỗi: `models/orders.sql`
- Repair unit: thường chỉ cần file model đó
- DAG role: model đó là node trung tâm cần sửa
- LLM task: đổi ref sai về ref đúng

### Ví dụ B: null customer id trong batch

- Fault: `batch_002_null_customer_id`
- Node lỗi: thường xuất phát từ staging/quality logic
- Repair unit: `models/staging/stg_customers.sql` hoặc `data/quarantine/` logic
- DAG role: sửa upstream để invalid row không làm downstream fail
- LLM task: quarantine hoặc normalize, không weaken test

### Ví dụ C: malformed YAML

- Fault: `C05_malformed_schema_yml`
- Node lỗi: schema YAML
- Repair unit: file YAML đó
- DAG role: parse/config failure, nên node này là blocking hơn là model DAG symptom
- LLM task: sửa cấu trúc YAML, không chỉnh model để né lỗi

## 10. Tóm tắt ngắn

- Không có bước random synthesize data tổng quát cho mỗi run.
- Batch mode dùng batch thật có sẵn và copy vào working_raw.
- Scenario mode chèn fault có chủ đích bằng script.
- Repair unit là cụm sửa tối thiểu, không phải chỉ một model hay một lỗi đơn lẻ.
- DAG được lấy từ manifest, rồi dùng failure overlap để phân biệt root cause và symptom.
- Gộp theo dbt nodes nghĩa là gom lỗi theo node graph của dbt để tránh sửa trùng hoặc sửa nhầm downstream symptom.
- Cơ chế hiện tại bắt dựa trên dependency context + similar failure context + repair history, không chỉ dựa vào file lỗi cô lập.

## 11. File liên quan để đọc thêm

- [System execution flow](system_execution_flow.md)
- [HCC và HiL architecture](hcc_hil_architecture.md)
- [llm_patch_pipeline.py](../experiments/agent/llm_patch_pipeline.py)
- [scenario_ground_truth.json](../experiments/benchmark/scenario_ground_truth.json)