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
  const ops = c.config.operations || [];
  const allowIssue = ["issue.read", "issue.comment"].every((k) =>
    ops.includes(k),
  );
  const allowSession = ["session.read", "session.progress"].every((k) =>
    ops.includes(k),
  );
  const active =
    data?.state && ["reserved", "receipt_ready"].includes(data.state);
  const uncertain =
    data?.state && ["sending", "uncertain", "confirmed"].includes(data.state);
  if (!allowIssue && !allowSession) return null;
  return (
    <details>
      <summary>一次性收件回执</summary>
      <ErrorLine text={error} />
      {data && (
        <div className="stack">
          <p>
            只允许下一条匹配事件使用固定中文模板。退出登录或本次登录失效后，未发送的授权作废。不会授权开工、发布结果或修改工单状态。模板不包含用户正文。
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
                · {data.state}
              </b>
              <span>
                来源用户 {data.author} {data.issue && " · 工单 " + data.issue}
              </span>
              <span>有效至 {fullTime(data.expires)}</span>
            </div>
          )}
          {uncertain ? (
            <p>已有发送记录。请先核对原端结果，勿重复授权。</p>
          ) : active ? (
            <Form
              label="撤回本次许可"
              danger
              submit={async () => {
                await api(path, "DELETE");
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
              label="确认仅授权一次"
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
                });
                refresh();
                notify("已限定一次。仅接受许可生效后的新事件。");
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
                  onChange={(e) => choose(e.target.value)}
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
              <label>
                有效秒数（30 至 900）
                <input
                  name="seconds"
                  type="number"
                  min={30}
                  max={900}
                  defaultValue={300}
                  required
                />
              </label>
              <label>
                输入“仅允许一条固定收件回执”确认
                <input name="confirmation" required autoComplete="off" />
              </label>
              <small>
                超时或来源不匹配时，保持人工审批。请先确认旧系统已交还这一来源的回复权。
              </small>
            </Form>
          )}
        </div>
      )}
    </details>
  );
}
