import { useState } from "react";
import {
  api,
  ErrorLine,
  Form,
  fullTime,
  useDesk,
  useResource,
  val,
} from "./ui";
import type { Connection } from "./types";

type ReceiptInfo = {
  available: boolean;
  kind?: string;
  expires?: number;
  state?: string;
  author?: string;
  issue?: string;
  window_kind?: string;
  max_receipts?: number;
  used?: number;
  succeeded?: number;
  pending?: number;
  sending?: number;
  uncertain?: number;
};

const labels: Record<string, string> = {
  open: "已开启",
  exhausted: "已达上限",
  expired: "已过期",
  paused: "已暂停",
  withdrawn: "已撤回",
  reconcile: "需核对原端",
};

export function ReceiptPermission({
  connection: c,
}: {
  connection: Connection;
}) {
  const { p, refresh, notify } = useDesk();
  const path = p + "/connections/" + c.id + "/receipt-permission";
  const { data, error } = useResource<ReceiptInfo>(path);
  const [kind, choose] = useState("");
  const [multiple, selectMode] = useState(false);
  const isWindow = data?.max_receipts != null;
  const batch = multiple && !!kind && kind === data?.window_kind;
  const confirmation = batch
    ? "仅在本时段限量发送固定收件回执"
    : "仅允许一条固定收件回执";
  const ops = c.config.operations || [];
  const allowIssue = ["issue.read", "issue.comment"].every((k) =>
    ops.includes(k),
  );
  const allowSession = ["session.read", "session.progress"].every((k) =>
    ops.includes(k),
  );
  const active =
    isWindow ||
    (data?.state && ["reserved", "receipt_ready"].includes(data.state));
  const uncertain =
    data?.state && ["sending", "uncertain", "confirmed"].includes(data.state);
  if (!allowIssue && !allowSession) return null;
  return (
    <details>
      <summary>
        {data?.window_kind || isWindow ? "固定收件回执" : "一次性收件回执"}
      </summary>
      <ErrorLine text={error} />
      {data && (
        <div className="stack">
          <p>
            默认仅向下一条符合条件的新事件发送固定中文回执。退出登录或本次登录失效后，未发送的授权作废。不会授权开工、发布结果或修改工单状态。模板不包含用户正文。
          </p>
          {!c.config.writeback && (
            <p>
              仅收件模式。新卡只选 issue.read、issue.comment，原生会话只选
              session.read、session.progress。选择其中一组。结果回写保持关闭。
            </p>
          )}
          {data.state && (
            <div className="notice stack">
              <b>
                {data.kind === "issue.create" ? "新卡收件" : "原生会话首条进度"}{" "}
                · {(isWindow && labels[data.state]) || data.state}
              </b>
              <span>
                来源用户 {data.author} {data.issue && " · 工单 " + data.issue}
              </span>
              {isWindow && (
                <>
                  <span>
                    已占用 {data.used} / {data.max_receipts} · 平台返回成功{" "}
                    {data.succeeded}
                  </span>
                  <span>
                    待发 {data.pending} · 发送中 {data.sending} · 结果不明{" "}
                    {data.uncertain}
                  </span>
                  {["paused", "reconcile"].includes(data.state) && (
                    <span>
                      先核对原端的作者、目标与实际结果。停止新增发送，不要重试。未确认的记录会保留。
                    </span>
                  )}
                </>
              )}
              <span>有效至 {fullTime(data.expires)}</span>
            </div>
          )}
          {uncertain ? (
            <p>已有发送记录。请先核对原端结果，勿重复授权。</p>
          ) : active ? (
            <Form
              label={isWindow ? "关闭时段并撤回待发回执" : "撤回本次许可"}
              danger
              submit={async () => {
                await api(path, "DELETE");
                selectMode(false);
                refresh();
                notify("已撤回尚未发送的许可");
              }}
            >
              <p>已在发送中的操作无法撤回。</p>
            </Form>
          ) : !data.available ? (
            <p>
              当前不可用。请核对组织应用、团队、自动路由和审批策略。仅发回执时，请关闭结果回写，且只选对应的两项操作。试点项目不可写入。
            </p>
          ) : (
            <Form
              label={batch ? "确认开启限量收件" : "确认仅授权一次"}
              disabled={!kind}
              submit={async (f) => {
                await api(path, "PUT", {
                  kind,
                  app: c.identity,
                  team: c.config.team,
                  author: val(f, "author"),
                  issue: kind === "session.created" ? val(f, "issue") : null,
                  seconds: Number(val(f, "seconds")),
                  confirmation: val(f, "confirmation"),
                  ...(batch
                    ? { max_receipts: Number(val(f, "max_receipts")) }
                    : {}),
                });
                refresh();
                notify(
                  batch
                    ? "已开启限量收件。仅包括时段内的新事件。"
                    : "已限定一次。仅接受许可生效后的新事件。",
                );
                selectMode(false);
              }}
            >
              <p>
                应用 {c.identity} · 团队 {c.config.team}
              </p>
              <label>
                回执类型
                <select
                  required
                  value={kind}
                  onChange={(e) => {
                    choose(e.target.value);
                    selectMode(false);
                  }}
                >
                  <option value="">请选择一项</option>
                  {allowIssue && (
                    <option value="issue.create">新卡原处收件，60 秒内</option>
                  )}
                  {allowSession && (
                    <option value="session.created">
                      原生会话首次进度，10 秒内
                    </option>
                  )}
                </select>
              </label>
              {kind && (
                <div className="notice">
                  {kind === "session.created"
                    ? "已收到请求，正在等待开工审核。此回执不代表已接单或已开始执行。"
                    : "已收到工单〔原 ID〕。收件时间〔UTC〕。来源为 Linear 新建工单事件（〔来源摘要〕）。收件时待分流，尚未确认接单或开工。"}
                </div>
              )}
              <label>
                Linear 发起人用户 ID
                <input
                  name="author"
                  required
                  maxLength={128}
                  autoComplete="off"
                />
              </label>
              {kind === "session.created" && (
                <label>
                  原工单 ID
                  <input name="issue" required autoComplete="off" />
                </label>
              )}
              {kind && data.window_kind === kind && (
                <label>
                  <input
                    type="checkbox"
                    name="window"
                    checked={batch}
                    onChange={(e) => selectMode(e.target.checked)}
                  />
                  允许本时段内的多条新回执
                </label>
              )}
              {batch && (
                <>
                  <p>
                    仅限以上同一团队、应用和发起人
                    {kind === "session.created" && "及指定工单"}
                    。每个来源只确认一次，预留即扣减。发送异常、到期或额度用尽后需人工核对，不会自动续期。
                  </p>
                  <label>
                    回执条数上限（2 至 20）
                    <input
                      name="max_receipts"
                      type="number"
                      min={2}
                      max={20}
                      defaultValue={2}
                      required
                    />
                  </label>
                </>
              )}
              <label key={batch ? "window" : "single"}>
                有效秒数（30 至 {batch ? "28800" : "900"}）
                <input
                  name="seconds"
                  type="number"
                  min={30}
                  max={batch ? 28800 : 900}
                  defaultValue={300}
                  required
                />
              </label>
              <label>
                输入“{confirmation}”确认
                <input
                  key={confirmation}
                  name="confirmation"
                  required
                  autoComplete="off"
                />
              </label>
              <small>
                {c.config.writeback
                  ? "未获授权的普通回复仍需审批。"
                  : "超时或来源不匹配时不发送，不转为普通回复。"}
                请先确认旧系统已交还这一来源的回复权。
              </small>
            </Form>
          )}
        </div>
      )}
    </details>
  );
}
