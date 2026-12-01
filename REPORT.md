# Báo cáo Lab Day 17 — Agent Knowledge Base

**Họ tên / MSSV:** Lê Nguyễn Hoàng Sơn - 2A202603686. **Provider / model:** OpenAI, strong `gpt-6-luna`, fast `gpt-4o-mini`.

## 0. Đọc repo

Các hệ truy hồi dùng chung generator tầng strong; closed_book dùng prompt riêng cùng tầng. `llm.imap()` gộp token của worker, chi phí judge tách riêng. Metadata trang gồm URL, tiêu đề, section, prev/next, links và symbols. Agentic dùng links/next; graph deterministic dùng section, next, links và symbols.

25 câu gồm 13 single-hop, 4 multi-hop, 3 cross-component, 2 aggregation, 2 unanswerable và 1 conflict. Giả thuyết là flat gặp khó khi ghép bằng chứng nhiều trang. Mục 7 đối chiếu theo nhóm.

## 1. Corpus

| Section | Trang | Section | Trang |
|---|---:|---|---:|
| about | 5 | graph-nexus | 3 |
| basics | 8 | installing | 10 |
| best-practices | 7 | integrations | 6 |
| examples | 13 | site | 1 |
| features | 12 | timeline-js | 24 |
| timeline-react | 21 | **Tổng** | **110** |

Thân Markdown ngắn nhất là `examples-teammessages` (105 ký tự), dài nhất là `graph-nexus-timeline-js-api` (41.246). Ba symbol xuất hiện trên nhiều trang nhất là `Chart.load` (12), `Chart.layout` (10) và `Chart.foreground` (8).

Có 16 cặp giữa các section đạt Jaccard ≥ 0,5 trên shingle 5 từ, với 32 trang tham gia. Hai trang handling-time của Timeline JS và Timeline React đạt 0,9784. Các đoạn gần giống có thể cùng chiếm chỗ trong top-k. Với PDF export, dữ kiện về phụ thuộc nằm ở cả trang tính năng và trang security. Truy hồi thiếu một phía sẽ thiếu căn cứ để nhận diện mâu thuẫn.

## 2. Chunking và BM25

| Chiến lược | Chunk | Có gold page trong top-6 | Gold-page recall trung bình |
|---|---:|---:|---:|
| fixed | 499 | 23/23 | 92,03% |
| heading | 808 | 23/23 | 93,48% |

Đo offline trên 23 câu có gold, tắt embedding và chỉ đếm slug duy nhất trong top-6 chunk. Chỉ q11 đổi số gold page thu được, từ 2/3 lên 3/3. Breadcrumb đưa tên mục vào đoạn để BM25 có thể khớp truy vấn theo ngữ cảnh. Tokenizer giữ tên API đầy đủ và tách camelCase, giúp khớp cả tên API lẫn từ thành phần.

| Câu | Gold tìm thấy/tổng, fixed | Gold tìm thấy/tổng, heading | Ký tự top-6 fixed / heading |
|---|---:|---:|---:|
| q01 | 1/1 | 1/1 | 6.003 / 1.600 |
| q02 | 1/1 | 1/1 | 6.019 / 2.326 |
| q06 | 2/2 | 2/2 | 7.050 / 3.982 |
| q09 | 1/2 | 1/2 | 7.200 / 6.982 |
| q11 | 2/3 | 3/3 | 7.200 / 3.300 |

Median độ dài chunk là 1.200 ký tự với fixed và 386 với heading. Cùng lấy sáu chunk nhưng ngân sách văn bản khác nhau. Ở q11, heading đưa đủ ba trang vào 3.300 ký tự.

## 3. Agentic loop

Trace từ cache benchmark. Agentic dừng sau 1/2/3 bước ở 18/6/1 câu và dùng 58 lượt so với 25 của flat.

| Câu | Hành động | Lượt agentic / flat |
|---|---|---:|
| q01 | `answer`, judge xác nhận đủ | 2 / 1 |
| q06 | `search → answer`, thêm bằng chứng | 3 / 1 |
| q24 | Ba lần `search`, lần cuối không thêm evidence | 4 / 1 |
| Ca PDF ngoài benchmark | `follow_links → answer` theo chỉ dẫn. Đúng bốn tiêu đề, flat từ chối. | 3 / 1 |

Ở q11, judge kết thúc ngay với `sufficient=true` khi có 2/3 gold. Agentic chỉ nêu phía PDFKit và bị chấm 0.

Trên 25 câu, agentic dùng 28.264 token vào / 942 ra ở fast và 19.028 / 2.049 ở strong. Flat dùng 24.967 / 2.122 ở strong. Agentic gọi nhiều hơn nhưng dùng ít token strong hơn, nên chi phí mẫu thấp hơn (0,00247 so với 0,00285 USD/câu).

## 4. Compiled wiki

Wiki biên dịch 110 trang thành 22 chủ đề. Trong 9 dòng `CONFLICT` ở `data/wiki/_lint.md`, có **1 mâu thuẫn rõ, 7 báo sai, 1 chưa đủ căn cứ** theo tiêu chí cùng đối tượng, phiên bản và điều kiện.

| Dòng | Kiểm tra nguồn |
|---|---|
| export | **Thật.** Trang PDF Export nói bộ ghi tích hợp và không phụ thuộc. Third-party Libraries nói dùng PDFKit, có thể dùng SVG-to-PDFKit. |
| data-loading | **Sai.** Plain JavaScript bước 2 gọi `GraphNexus.create().then(... chart.load(data))`. Dữ liệu được khai báo trước, còn tải vào chart diễn ra sau khi tạo xong, đúng với Chart Basics. |
| build-typescript | **Sai.** Timeline JS Architecture mô tả module Timeline không thêm vào global scope. Importing Nexus nói bundle CommonJS/UMD của Nexus đặt global `GraphNexus` để tương thích. Hai nguồn có phạm vi khác nhau. |
| 3d-view, layouts | **Sai cả hai.** Ví dụ 3D chỉ đưa một tập lựa chọn. Supplier Network thực tế có cả Tweak, đúng với danh sách bảy layout ở trang site. |
| accessibility | **Sai.** Timeline JS Docs chỉ trỏ đến trang Accessibility. Hỗ trợ event và tùy biến thao tác bàn phím tương thích với việc không có điều hướng bàn phím mặc định. |
| getting-started | **Sai nguồn.** Trang tổng quan chỉ dẫn link PDF Export. Webpack có nói đến phụ thuộc, nhưng dòng lint gán phát biểu đối lập cho trang tổng quan. |
| time | **Sai.** Mô tả UTC bất kể múi giờ chỉ áp dụng đầu vào epoch milliseconds. Tài liệu cũng hướng dẫn hiển thị giờ địa phương với đầu vào khác. |
| dependencies-security | **Chưa rõ.** Best Practices yêu cầu làm rối khi phân phối, còn Timeline JS Obfuscation Requirements nói mã ES module đọc được và không cần làm rối. Hai trang dùng tên Graph Nexus, song nằm ở bộ tài liệu và bối cảnh đóng gói khác nhau. Chưa đủ thông tin để khẳng định chúng áp dụng cùng bản phân phối. |

Chi phí wiki theo giá mẫu là 0,4350 USD cho 132 lượt, 182.443 token vào và 51.065 token ra.

## 5. Knowledge graph

| Nhóm | Loại và số lượng |
|---|---|
| Node tài liệu | Page 110, Section 11 |
| Node API | Symbol 266, Object 11 |
| Node còn lại | Feature 214, Value 119, Option 111, Component 79, Method 59, Event 29, Mode 27, Library 25 |
| Cạnh deterministic (1.242) | MENTIONS 434, LINKS_TO 347, MEMBER_OF 256, IN_SECTION 110, NEXT 95 |
| Cạnh LLM (683) | CONFIGURED_BY 241, REQUIRES 131, DEFAULT_IS 111, PART_OF 108, IGNORES 34, INCOMPATIBLE_WITH 26, ALTERNATIVE_TO 18, REPLACED_BY 14 |
| Cạnh derived (1.542) | MENTIONED_IN 1.024, RELATED 518 |

Graph đầy đủ có 1.061 node và 3.467 cạnh. Tất cả 110 phản hồi trang đều parse được thành mảng. Trong 686 triple ứng viên, giữ 683, loại do ontology 0/686 (0%) và do evidence 3/686 (0,44%). Chi phí index toàn bộ 110 lượt là 138.101 token vào, 170.747 token ra, ước tính 1,9837 USD kể cả phần được phát lại từ cache.

Ba triple hữu ích đã đối chiếu: `map mode REQUIRES Leaflet.js` và `map mode INCOMPATIBLE_WITH opening combos` trong `graph-nexus-basics-map-mode`, cùng `chart.load REQUIRES GraphNexus.create` trong `graph-nexus-basics-loading-data`. Một triple thiếu ngữ cảnh lọt qua là `standardRowHeight DEFAULT_IS 24`. Bảng ở `graph-nexus-timeline-js-migration` ghi 18 trước 2.0 và 24 ở 2.0. Trích đoạn có đủ từ để qua bộ lọc, nhưng cạnh bỏ điều kiện phiên bản nên diễn giải mặc định chung sẽ sai.

**Tùy chọn `SIMILAR_TO`.** Jaccard ≥ 0,5 và tối thiểu 3 trang mỗi thực thể nối 158 cặp cùng loại thành 316 cạnh có hướng. Tổng tăng lên 3.783 cạnh, không gọi thêm LLM. Recall trên 7 câu giữ ở 78,57% (graph) và 92,86% (hybrid). Mục 7 dùng graph gốc. Chưa đo precision hoặc accuracy khi thêm cạnh.

## 6. GraphRAG

Tái dựng từ graph gốc, 2 hop. Flat top-6 và prompt GraphRAG đều khớp khóa của lần trả lời đã lưu trong cache.

| Hạng | Flat top-6 | Sáu passage của GraphRAG |
|---:|---|---|
| 1 | integrations-third-party-libraries#2 | features-pdf-export#0 |
| 2 | about-security#1 | basics-architecture#2 |
| 3 | basics-architecture#2 | features-chart-export#0 |
| 4 | graph-nexus#6 | best-practices-resizing-components#6 |
| 5 | features-chart-export#0 | graph-nexus#6 |
| 6 | features-pdf-export#0 | timeline-react-export#1 |

Thêm tiền tố `graph-nexus-` cho slug rút gọn. Ngưỡng hub 40 cho **179 node, 334 cạnh, 54 trang**. Bỏ ngưỡng cho **288 node, 665 cạnh, 88 trang**. Bộ xếp hạng giữ đúng cùng 40 fact theo `MAX_FACTS`. Số lần được fact trích dẫn và điểm BM25 giữ nguyên sáu passage theo `MAX_PAGES`. Toàn bộ ngữ cảnh giống nhau từng ký tự.

**Các trang được BFS thăm.** Cột thứ hai là các trang thêm khi bỏ ngưỡng. Ghép tiền tố và hậu tố để có slug đầy đủ. “Gốc” dùng nguyên slug.

| Tiền tố | Ngưỡng 40 | Thêm khi bỏ ngưỡng |
|---|---|---|
| Gốc | examples, examples-shipmentlanes, graph-nexus, graph-nexus-api, graph-nexus-api-signatures, site | examples-centrality |
| graph-nexus-about- | performance, security | accessibility, alpha-beta-features, deprecation-process |
| graph-nexus-basics- | architecture, chart-basics, combos, loading-data, map-mode, time-bar | events-basics, layout-basics |
| graph-nexus-best-practices- | asynchronous-javascript, cross-origin-images-cors, image-formats, obfuscation-requirements, resizing-components, troubleshooting | coding-and-testing-tips |
| graph-nexus-features- | 3d-view, chart-export, combos-concepts, pdf-export, time-zones | aggregate-links, fonts-and-font-icons, graph-centrality, graph-engine, node-and-combo-styling, right-to-left-text, self-links |
| graph-nexus-installing-using-graph-nexus-with- | angular, plain-javascript, react, rollup, vue, webpack | - |
| graph-nexus-installing- | graph-nexus-and-typescript, installing-graph-nexus, upgrading | importing-graph-nexus |
| graph-nexus-integrations- | react-reference, third-party-libraries, webgl | angular-reference, neo4j-tutorial, vue-reference |
| graph-nexus-timeline-js- | docs, entities, events, export, getting-started, time-series-charts, timeline-basics, updating-data | accessibility, alpha-beta-features, api, architecture, font-icons, graph-nexus-integration, handling-data, handling-events, handling-time, heatmap, markers, migration, obfuscation-requirements, scales, time-zones, updating |
| graph-nexus-timeline-react- | api, docs, entities, events, export, getting-started, state-management, time-series-charts, timeline-basics | - |

## 7. Benchmark

150 cặp, 0 lỗi, 0 câu trả lời rỗng. Bản cũ có 20 câu trả lời rỗng ở mức 500 token và 12 phản hồi extraction rỗng ở 2.400 token. Bản mới dùng floor 8.192 và giữ cache hợp lệ. Cache cũ thiếu số reasoning token riêng.

| system | accuracy | gold-page recall | latency (s) | LLM calls | tokens in / out | cost / q (USD) | errors |
|---|---|---|---|---|---|---|---|
| closed_book | 34% | 0% | 7.01 | 1.0 | 51 / 770 | 0.0078 | 0 |
| flat | 88% | 93% | 1.60 | 1.0 | 999 / 85 | 0.0028 | 0 |
| agentic | 90% | 92% | 3.29 | 2.3 | 1892 / 120 | 0.0025 | 0 |
| wiki | 46% | 98% | 1.87 | 1.0 | 1393 / 109 | 0.0039 | 0 |
| graph | 72% | 89% | 1.69 | 1.0 | 2607 / 92 | 0.0061 | 0 |
| hybrid | 88% | 98% | 1.86 | 1.0 | 2682 / 124 | 0.0066 | 0 |

**Flat so với graph.** Flat hơn ở single-hop (96,2% so với 76,9%), multi-hop (87,5% so với 50%) và cross-component (66,7% so với 50%). Graph dẫn aggregation (100% so với 75%, hai câu). Hai hệ hòa ở conflict và unanswerable. Năm ca graph từ chối dưới đây cộng đúng 4 điểm chênh lệch trên 25 câu; các ca còn lại bù trừ nhau. Như vậy giả thuyết flat yếu hơn graph khi phải ghép nhiều trang không được ủng hộ trong lần chạy này. Flat vẫn chỉ đạt một phần ở q14, q18 và q11.

| Câu | Graph / flat | Đối chiếu ngữ cảnh của graph |
|---|---:|---|
| q14 | 0 / 0,5 | Có cả hai slug migration. Fact nói về lens và priority; passage React #1 chỉ giới thiệu. Flat có React #3 nói thay đổi giống nhau. |
| q17 | 0 / 1 | BFS tới cả hai trang gold, nhưng ngữ cảnh chỉ giữ Aggregate Links. Flat lấy thêm hướng dẫn beta an toàn cho production và có thể đổi API. |
| q18 | 0 / 0,5 | BFS không tới hai trang gold. Flat lấy được quy tắc major release và sáu tháng, thiếu nhịp phát hành hằng năm. |
| q19 | 0 / 1 | Graph có Upgrading #5 chứa nguyên nhân đổi UMD/ESM. Lời từ chối bỏ qua bằng chứng một phần; flat có thêm #6 và #7 cho hai cách sửa. |
| q20 | 0 / 1 | BFS tới Upgrading nhưng bộ xếp hạng bỏ trang này khỏi ngữ cảnh. Flat có Upgrading #4 và Troubleshooting #0, trả đúng `GraphNexus.info()`. |

**Recall và accuracy.** q11 đạt 3/3 gold ở cả flat và graph, nhưng hai prompt đều thiếu `graph-nexus-features-pdf-export#1` chứa câu bộ ghi tích hợp. Cả hai chỉ có #0 giới thiệu PDF Export. Fact graph trích cùng slug cũng thiếu ý này. Hai hệ chọn phía PDFKit và cùng được 0,5. Trung bình trên 25 câu, số slug trong `pages` là flat 3,56; agentic 3,00; wiki 13,92; graph 17,80; hybrid 18,24. Recall tính trên 23 câu có gold. Wiki đếm slug trích trong bài biên dịch, còn graph tính cả nguồn fact và passage, nên các hệ có ngân sách nguồn khác nhau.

**Wiki q03.** Trang Layout Basics nói organic là mặc định và là force-directed. Notes mất ý force-directed, phần compile giữ mặc định và chunk tương ứng đã lọt top-6. Generator vẫn từ chối. Đây là mất dữ kiện ở notes và bỏ qua dữ kiện còn lại lúc trả lời.

**Chi phí.** Giá mẫu USD/triệu token vào/ra là strong 2/10 và fast 0,1/0,5, chưa đối soát hóa đơn. Chi phí/câu tính token gốc khi phát cache và loại lượt judge. Wiki, graph và hybrid đều đắt hơn flat mỗi câu nên không hòa vốn với flat.

**Chấm tay câu trả lời gốc theo rubric.**

| Hệ / câu | Chấm tay | Judge | Căn cứ |
|---|---:|---:|---|
| flat q09 | 0,5 | 0,5 | Có đóng/mở lại combo, thiếu cấm mở combo trong map mode. |
| wiki q02 | 0,5 | 0,5 | Đúng lệnh bật Canvas, thiếu thời điểm trước khi tạo chart. |
| agentic q12 | 0,5 | 0,5 | Đúng font và ký tự thay thế, thiếu giải pháp SVG. |
| wiki q19 | 0,5 | 0,5 | Có hai cách sửa, thiếu lý do đổi UMD/ESM ở 6.10. |
| wiki q11 | 1 | 1 | Nêu và dẫn nguồn hai phía mâu thuẫn. |
| agentic q11 | 0,5 | 0 | Chọn một phía. Rubric riêng cho conflict quy định 0,5. |

Khớp 5/6 ca. Judge dùng cùng model với generator nên có thể ưu tiên lối trả lời quen thuộc của chính model. Judge cũng có thể ưu tiên câu dài vì diễn giải dài trông có vẻ đầy đủ. Ở q02, wiki dài hơn nhưng vẫn thiếu một điều kiện bắt buộc và chỉ đạt 0,5. Mẫu này kiểm tra cách áp rubric; cần judge độc lập và cặp câu trả lời cùng nội dung nhưng khác độ dài để đo hai thiên lệch.

**Bootstrap.** Ghép cặp theo ID, lấy lại 25 ID có hoàn lại 1.000 lần, seed 17. Hiệu accuracy so với flat và khoảng phân vị 95% theo điểm phần trăm: agentic +2 [−4; +10], wiki −42 [−58; −26], graph −16 [−30; −2], hybrid 0 [−6; +6]. Tập chỉ có 25 câu, một lần sinh cho mỗi cặp và chỉ một câu conflict.

## 8. Khuyến nghị

Tôi chọn **flat** cho corpus này. Flat đạt 88% với 1,60 giây/câu, nhanh nhất trong các hệ có truy hồi. Agentic đạt 90% với chi phí token ước tính thấp hơn, nhưng mất 3,29 giây/câu và mức hơn 2 điểm phần trăm có khoảng tin cậy [−4; +10]. Hybrid ngang điểm flat và tốn nhiều token hơn. Ca q11 cho thấy việc đưa cả đoạn Dependencies vào top-k là ưu tiên cải thiện của flat.
