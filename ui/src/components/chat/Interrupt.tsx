import { uploadFormFile } from "./attachments";
import { DynamicForm, type DynamicFormProps } from "./DynamicForm";
import { useApp } from "../../context";
import { useState } from "react";
import { ConfirmCard } from "../intel/FeedbackBar";
import { arr, obj, str } from "../../format";

export function Interrupt({ value, onResume, disabled }: { value: unknown; onResume: (v: unknown) => void; disabled?: boolean }) {
  const { me } = useApp();
  const [text, setText] = useState("");
  const [revising, setRevising] = useState(false);
  const o = obj(value);
  const atherComponent = obj(obj(o.additional_kwargs).ui_components);
  if (atherComponent.name === "dynamic_form" && atherComponent.props) o.props = atherComponent.props;
  if ((o.type === "dynamic_form" || atherComponent.name === "dynamic_form") && o.props) {
    return <fieldset disabled={disabled} className="border-0 p-0 m-0 min-w-0">{Boolean(o.validation_error) && <p role="alert">{str(o.validation_error)}</p>}<DynamicForm workspaceId={me?.workspace_id ?? ""} userId={me?.user_id ?? ""} email="" conversationId="" isActive={!disabled} embedded uiProps={o.props as DynamicFormProps["uiProps"]} onFileUpload={uploadFormFile} onSubmit={values => onResume(values)} /></fieldset>;
  }
  if (o.type === "approval" && o.approval_token) {
    return <><fieldset disabled={revising} className="border-0 p-0 m-0 min-w-0"><ConfirmCard title="Approve this action" detail={{ tool: o.tool, args: o.args }} busy={disabled}
      onConfirm={() => onResume({ approved: true, approval_token: o.approval_token })}
      onCancel={() => onResume({ approved: false })} /></fieldset>
      {!revising ? <button type="button" disabled={disabled} onClick={() => setRevising(true)}>Request changes</button> :
        <fieldset disabled={disabled} className="border-0 p-0 m-0 min-w-0"><DynamicForm workspaceId={me?.workspace_id ?? ""} userId={me?.user_id ?? ""} email="" conversationId="" embedded isActive={!disabled}
          uiProps={{ title: "Request changes to this proposal", description: "This declines the current proposal. The supervisor will request fresh approval for the revised action.",
            fields: [{id: "revision", type: "textarea", label: "What should change?", required: true}], submit_button_text: "Send requested changes", cancel_button_text: "Keep reviewing" }}
          onSubmit={values => { if (values.user_action === "Keep reviewing") { setRevising(false); return; } onResume({approved: false, feedback: str(obj(values.values).revision)}); }} /></fieldset>}
    </>;
  }
  const actions = arr(o.action_requests);
  if (actions.length) {
    return (
      <div className="stack">
        {actions.map((a, k) => {
          const r = obj(a);
          return (
            <ConfirmCard key={k} title={`Action tool wants to run: ${str(r.name ?? r.action ?? "action")}`}
              detail={{ ...(r.description ? { description: r.description } : {}), args: str(r.args ?? r.arguments) }}
              onConfirm={() => onResume({ decisions: actions.map(() => ({ type: "approve" })) })}
              onCancel={() => onResume({ decisions: actions.map(() => ({ type: "reject" })) })} />
          );
        })}
      </div>
    );
  }
  const q = str(o.question ?? o.prompt ?? o.message ?? (typeof value === "string" ? value : JSON.stringify(value)));
  const options = arr<string>(o.options);
  return (
    <div className="panel confirm">
      <div className="label" style={{ color: "var(--ai)" }}>? The analyst needs your answer</div>
      <div className="small" style={{ margin: "6px 0" }}>{q}</div>
      {options.length > 0 && <div className="row" style={{ marginBottom: 6 }}>{options.map((op) => <button key={op} disabled={disabled} onClick={() => onResume(op)}>{op}</button>)}</div>}
      <form className="row" onSubmit={(e) => { e.preventDefault(); if (text.trim()) onResume(text.trim()); }}>
        <input className="grow" value={text} onChange={(e) => setText(e.target.value)} placeholder="Your answer" aria-label="Answer" />
        <button type="submit" className="primary" disabled={disabled || !text.trim()}>Resume</button>
      </form>
    </div>
  );
}
