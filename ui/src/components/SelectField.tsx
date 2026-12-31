import { Children, Fragment, isValidElement, useId, useState, type ComponentProps, type ReactNode } from "react";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "./ui/select";

interface OptionProps { value?: string | number; children?: ReactNode; disabled?: boolean }
/** Declarative choices consumed by SelectField, never rendered as native controls. */
export function SelectOption(_props: OptionProps) { return null; }
function choices(children: ReactNode): OptionProps[] {
  return Children.toArray(children).flatMap(child => {
    if (!isValidElement<OptionProps>(child)) return [];
    if (child.type === Fragment) return choices(child.props.children);
    return child.type === SelectOption ? [child.props] : [];
  });
}
type Props = Omit<ComponentProps<typeof SelectTrigger>, "value" | "defaultValue" | "onChange" | "children"> & {
  value?: string | number; defaultValue?: string | number; onValueChange?: (value: string) => void;
  children: ReactNode; name?: string; required?: boolean;
};
const EMPTY = "__fundthesia_empty_choice__";
export function SelectField({ value, defaultValue, onValueChange, children, name, required, disabled, id, ...trigger }: Props) {
  const generatedId = useId();
  const options = choices(children);
  const [internal, setInternal] = useState(() => String(defaultValue ?? options[0]?.value ?? options[0]?.children ?? ""));
  const current = value === undefined ? internal : String(value);
  const encode = (v: string) => v || EMPTY;
  return <Select value={current} onValueChange={next => { const decoded = next === EMPTY ? "" : next; setInternal(decoded); onValueChange?.(decoded); }} name={name} required={required} disabled={disabled}>
    <SelectTrigger {...trigger} id={id ?? generatedId} disabled={disabled} data-value={current} className={`select-field ${trigger.className ?? ""}`}><SelectValue placeholder={options.find(option => String(option.value ?? option.children ?? "") === "")?.children ?? "Choose…"} /></SelectTrigger>
    <SelectContent sideOffset={6}>{options.map(option => {
      const raw = String(option.value ?? option.children ?? "");
      return <SelectItem key={raw} value={encode(raw)} data-value={raw} disabled={option.disabled}>{option.children}</SelectItem>;
    })}</SelectContent>
  </Select>;
}
