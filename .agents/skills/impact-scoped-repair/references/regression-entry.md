# 在原账本验证当前修复单元

从当轮清单取得每项的消费者、选择器、正式义务 ID、原运行 ID、回执槽位和消费入口。分别列出本组完整义务和其中获准补跑的义务。同一个选择器有多个消费者时，逐项保留实际受影响的义务。复用项按原规则单独读回。没有须重跑的义务时，凭已经核实的证据完成本组记录。

在被测 Git 根目录运行命令，用负责该账本的读者绝对路径替换 `READER`。先用其 `scripts/skill_baseline.py orchestrate-run --help` 核实参数。普通命名运行使用仓库 `scripts/skill_baseline.py`，省去两个部署选项。原版 `C:\jpre25\rel1148` 只支持旧入口。

## 候选变动后接续同一账本

在保存本轮基线前，记下原运行、Git 修订、源版本、当前代的输入指纹和计划摘要。已登记的部署在 `status` 中给出 `head`，本版还给出 `generation`。旧版从上次正式 `repair-apply` 的 `plan_sha256` 取得当前代。基线或本组修复改变目标修订或冻结输入时，修完本组就办理交接。普通仓库读者无法接续冻结代时，使用服务同一账本的已发布读者。没有合适的正式部署时，将缺口记在本组。

1. 由既有发布负责人为原根目录、同一个 SQLite 文件和同一运行登记目标读者。需要取得新指纹时，可在原仓库运行 `orchestrate-run --new-run PREVIEW-ID --receipt-action preview`，按原账本登记的消费者和完整义务集合预览。原账本用 `--all-members` 建立的，预览也用它。只读预览给出目标指纹，使用未占用的预览名。正式执行始终用原 `--resume-run`。
2. 初次从已审核的前驱接续，沿用原发布记录。已应用的 rel1148 修复代，或后续组改了候选时，使用发布负责人提供的新部署摘要和 v2 描述符。它绑定原始运行与源指纹、当前 Git 修订、目标指纹、前驱 `parent_generation` 和其实际 `base_head`。若前驱的旧版描述符仅存于发行归档，发布者可把原始字节置于读者的 `deployments/history/<原部署摘要>.json`。新代自动保留自身绑定。每组沿用本轮唯一的基线提交。
3. 用前驱指纹 `PARENT_FP` 和前驱头 `HEAD` 只读核对计划。确认完整成员、各义务的 `retained` 或 `requires-execution`、复用的原回执和本组范围。如果计划发现交集，先回到全轮清单合组。若留用项的原生 `case-report.json` 遗失，即使候选指纹未变，也需在同一运行用当前头和父代申请新代。核对 `report_losses` 中原付费尝试及其义务。只有原执行者、终态、剩余原件、资源归属和费用可复核，计划才可将该项列为 `requires-execution`。其他仍适用的义务继续留用。当本组跨消费者阶段时，规划与应用应传同一组实际义务 ID（含用来证明阶段顺序的留用项）。核对 `stage_scope`，完整账本仍按原规则对账。按已有本轮授权，用这次返回的 `plan_sha256` 原样应用。应用在同一事务登记原证据遗失并接续新代。旧回执 ID、原始结果和已付费用留在历史，只对获准刷新的义务进行新执行。两步都不启动测试。头、部署或输入变化时，重新核对正式绑定和计划。应用在账本写入前重核冻结输入和拟留用的原生证据。Windows 读者持有核实过的原件直到事务提交。原件变化或写入冲突会回滚本次遗失登记和代交接。后续单元接续时，沿前驱记录核对仍适用于留用回执的阶段关系，包括通过共同义务相连的单元。

```text
python -X utf8 -B READER/scripts/skill_baseline.py orchestrate-run --resume-run RUN --reader-deployment DEP --expect-deployment-sha256 DIGEST --expect-version VER --expect-fingerprint PARENT_FP --expect-head HEAD --receipt-action repair-plan --instance O1 --instance O2
python -X utf8 -B READER/scripts/skill_baseline.py orchestrate-run --resume-run RUN --reader-deployment DEP --expect-deployment-sha256 DIGEST --expect-version VER --expect-fingerprint PARENT_FP --expect-head HEAD --receipt-action repair-apply --plan-sha256 PLAN --instance O1 --instance O2
```

## 预览、执行和读回

候选与现有正式绑定一致时，从本节开始。下例中 O1 是可留用的 Quick Dev 义务，O2 是须补跑的 VDD 义务。两者在同一修复单元，选择器可以不同。

### 普通命名运行

旧账本尚未登记本组阶段关系，或无法确认时，将完整单元 O1、O2 一同传给 `preview`。规划器据此核对两个阶段的先后。查看 `stage_refresh` 和可派发批次的 `instances`，本例应只排 O2。与本组获准补跑的清单一致后，用与预览相同的两个 `--instance` 执行。若已知 O2 缺少有效阶段证据而预览为空，重新核对完整单元，保留未验证状态。账本已有可核实的本组阶段记录时，可按已登记范围只传须刷新项做预览和执行。

```text
python -X utf8 -B scripts/skill_baseline.py orchestrate-run --resume-run RUN --receipt-action preview --batch-policy full-compatible --instance O1 --instance O2
python -X utf8 -B scripts/skill_baseline.py orchestrate-run --resume-run RUN --receipt-action execute --batch-policy full-compatible --instance O1 --instance O2
python -X utf8 -B scripts/skill_baseline.py orchestrate-run --resume-run RUN --receipt-action status --batch-policy full-compatible --instance O1 --instance O2
```

### 已登记的部署修复代

沿用同一部署、原运行和当前代指纹 `FP`。若已应用的计划将 O1 列为 `retained`、O2 列为 `requires-execution`，预览和执行只传 O2，状态读回传 O1、O2。若两项都须刷新，预览和执行也传两项。

```text
python -X utf8 -B READER/scripts/skill_baseline.py orchestrate-run --resume-run RUN --reader-deployment DEP --expect-deployment-sha256 DIGEST --expect-version VER --expect-fingerprint FP --receipt-action preview --batch-policy full-compatible --instance O2
python -X utf8 -B READER/scripts/skill_baseline.py orchestrate-run --resume-run RUN --reader-deployment DEP --expect-deployment-sha256 DIGEST --expect-version VER --expect-fingerprint FP --receipt-action execute --batch-policy full-compatible --instance O2
python -X utf8 -B READER/scripts/skill_baseline.py orchestrate-run --resume-run RUN --reader-deployment DEP --expect-deployment-sha256 DIGEST --expect-version VER --expect-fingerprint FP --receipt-action status --batch-policy full-compatible --instance O1 --instance O2
```

### 核对本组结果

- `selected_instances` 应等于本次命令传入的义务。实际派发范围看可执行的 `batches[*].instances`，并核对 `consumer_stage`、`groups`、`selectors`、`runnable` 和拆批原因。用本组完整义务做最终 `status`。原流程要求证书时，按同一完整单元执行 `check`。核对本组阶段顺序后再进入下一单元。
- 消费者阶段按全量 `clean` 的顺序逐阶段排空。同一正式组跨阶段仍各自运行。阶段内按用例、执行与隔离契约、模块、资源租约及预算决定合批。共用一次物理执行时，逐义务结算槽位和结果。对跨阶段的旧通过，核对 `stage_refresh` 及每个阶段的实际成员、独立物理执行与结算先后。旧单进程同时服务两阶段时，两项均须刷新。倒序且可保留有效前阶段时，只补后阶段。已有按序的正式证明可直接留用。普通命名运行在原预算内刷新，部署代若已冻结为留用，则先带本组范围办理原账本交接。历史现场两对模块分别各有 280 个、116 个相同用例，但正式组不同，契约不完整、隔离状态未知，按原规则分开。
- 当场逐项核对 `verified_receipts[OID].slot`、`history` 中的 `receipt`、逻辑 `attempt`、物理 `physical_attempt`、`proof` 与 `outcome`。物理证据位于 `logs/receipt-runs/RUN/attempts/PHYSICAL-ATTEMPT/`，原运行的 `journal.sqlite` 维护槽位与历史。只有 `readback_complete` 为真、`unverified_instances` 为空、测试满足原判定且其余必需回执也读回，该组才算已验证。读回期间若源版本、当前组的实际输入、部署或账本头改变，保留相应错误，重新核对候选及原件。历史已裁定的证据遗失必须保留原结论。核对新通过回执是否确实来自另一次执行。
- 全轮仍有待办时，执行命令可能以退出码 1 返回 `partial`。按本组正式读回结果记录组状态。批次带 `receipt-other-consumer-stage-active` 时，已登记单元内有其他阶段在途。带 `receipt-earlier-consumer-stage-pending` 时，先按已核定的范围完成前阶段。若出现 `receipt-batch-frozen-scope-mismatch`，核对整个单元的候选和输入后按前述流程交接。等待它结束，以同一命名运行和本组范围再次预览、执行、读回。遇合批中断，用原命名运行和本节对应的预览、执行范围接续定向执行，核对原始监督、租约、预算及清理记录。单独的 `--receipt-action recover` 处理整次运行，仅在其未结算工作均属于本组，或原流程已授权整次恢复时使用。证实整个合批从未派发时，各义务记作未启动。之后的定向读回也核对与所选义务关联的全部零派发原件。任一必要原件缺失或损坏，保留未验证和原错误，即使后来已有通过回执。已有完整原生终态时按原件结算整批。归属不符或终态不明时保留未结算状态。缺少足以确认的证据时，保留错误原文和**已改、未验证**状态。

需要核对全量规划器时，可按消费者只读检查 `coverage` 的义务、物理组、批次和拒绝原因。

```text
python -X utf8 -B scripts/skill_baseline.py orchestrate-plan --mode clean --skill CONSUMER --target S1 --target S2
```

若原流程要求已发布证书，用支持该参数的读者做定向证书核验。它重开现有证书，并核对所选义务是否实际通过及其阶段顺序。证书缺失、拒绝或范围不符时记录原错误。

```text
python -X utf8 -B READER/scripts/skill_admission_release.py check --resume-run RUN --reader-deployment DEP --expect-deployment-sha256 DIGEST --expect-version VER --expect-fingerprint FP --batch-policy full-compatible --instance O1 --instance O2
```

## 旧读者和正式证书

先从 `clean` 规划读出消费者阶段、顺序、批次、义务和隔离要求，再映射到原账本的正式组、义务和槽位。如果本组横跨消费者，须保留完整阶段顺序。使用上一节的规划命令时，可去掉 `--skill CONSUMER` 一次查看所有相关阶段。同一正式组可能同时包含 Quick Dev 和 VDD 义务。即使选择器相同，也要在各自阶段按全量规划要求分别执行、排空。已按正确阶段正式验证的义务直接复用。

例如，全量规划先给出 `quick-dev` 的 `O_QD`、再给出 `vdd` 的 `O_VDD`，两者属于同一正式组。分别从原命名运行调用旧读者。第一条结束后核对该阶段确已执行并达到计划要求的终态，再执行下一条。在某一阶段有多个同批义务时，该条命令只列出该批的实际义务。全量规划要求跨正式组共享一次执行，而旧读者无法实现，或无法确定批次归属时，将所缺能力记入本组，等待支持该契约的正式读者。

```text
python -X utf8 -B READER/scripts/skill_baseline.py orchestrate-run --resume-run RUN --reader-deployment DEP --expect-deployment-sha256 DIGEST --expect-version VER --expect-fingerprint FP --receipt-action execute --instance O_QD
python -X utf8 -B READER/scripts/skill_baseline.py orchestrate-run --resume-run RUN --reader-deployment DEP --expect-deployment-sha256 DIGEST --expect-version VER --expect-fingerprint FP --receipt-action execute --instance O_VDD
```

普通仓库读者省去两个部署选项。旧版 `status` 的 `accepted_pass` 只能定位账本记录。用证书或原流程认可的证据核对各阶段的实际执行。

若已有覆盖本组的证书，从原消费路径用负责原运行的读者执行 `check`。它会复核整张已发布证书和底层原始证据。对照其运行、头、源版本、指纹、作用域及 `proofs[OID]` 的 `kind`、`receipt`、`attempt`，与原槽位和历史逐项匹配。沿各义务的实际尝试定位原生进程和终态，核对阶段成员、先后和该阶段是否已排空。全量要求分别执行的两个阶段必须有各自独立的物理执行。哪怕两条义务都在 `all-tested` 证书中，若追溯到同一次物理执行，仍将阶段证据记为不足。普通命名运行只需原 `--resume-run RUN`，可保留版本和指纹校验。独立部署读者使用完整绑定。

```text
python -X utf8 -B READER/scripts/skill_admission_release.py check --resume-run RUN --reader-deployment DEP --expect-deployment-sha256 DIGEST --expect-version VER --expect-fingerprint FP
```

旧运行没有当前头的证书、证书不覆盖该项或深读失败时，保留本组未验证，记录具体缺口。只使用原规则认可的其他正式深读入口。不要为补读回而发布新证书、重跑无关测试、复制隔离回执或启用整轮准入。VDD 与 Quick Dev 的最终消费仍走原有验收流程。
