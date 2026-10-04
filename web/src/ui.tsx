import { ReactNode } from "react";
import { X, ChevronRight, PackageOpen, ArrowUpRight } from "lucide-react";
import { rub } from "./api";
export function Card({
  children,
  className = "",
}: {
  children: ReactNode;
  className?: string;
}) {
  return <section className={"card " + className}>{children}</section>;
}
export function Empty({
  title = "Здесь пока пусто",
  text,
  action,
}: {
  title?: string;
  text?: string;
  action?: ReactNode;
}) {
  return (
    <div className="empty">
      <PackageOpen size={32} />
      <h3>{title}</h3>
      <p>{text}</p>
      {action}
    </div>
  );
}
export function Heading({
  title,
  sub,
  action,
}: {
  title: string;
  sub?: string;
  action?: ReactNode;
}) {
  return (
    <div className="heading">
      <div>
        <h1>{title}</h1>
        {sub && <p>{sub}</p>}
      </div>
      {action}
    </div>
  );
}
export function Metric({
  label,
  value,
  sub,
  tone,
}: {
  label: string;
  value: ReactNode;
  sub?: ReactNode;
  tone?: string;
}) {
  return (
    <div className={"metric " + (tone || "")}>
      <span>{label}</span>
      <strong>{value}</strong>
      {sub && <small>{sub}</small>}
    </div>
  );
}
export function Money({ value }: { value: number }) {
  return (
    <span className={value < 0 ? "negative" : value > 0 ? "positive" : ""}>
      {rub(value)}
    </span>
  );
}
export function Tabs({
  options,
  value,
  onChange,
}: {
  options: { id: string; label: string }[];
  value: string;
  onChange: (x: string) => void;
}) {
  return (
    <div className="tabs">
      {options.map((x) => (
        <button
          key={x.id}
          className={value === x.id ? "selected" : ""}
          onClick={() => onChange(x.id)}
        >
          {x.label}
        </button>
      ))}
    </div>
  );
}
export function Modal({
  title,
  children,
  onClose,
}: {
  title: string;
  children: ReactNode;
  onClose: () => void;
}) {
  return (
    <div
      className="backdrop"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <section
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className="modal"
      >
        <div className="modal-head">
          <h2>{title}</h2>
          <button
            className="icon-button"
            aria-label="Закрыть"
            onClick={onClose}
          >
            <X />
          </button>
        </div>
        {children}
      </section>
    </div>
  );
}
export function LinkRow({
  icon,
  children,
  sub,
  onClick,
}: {
  icon?: ReactNode;
  children: ReactNode;
  sub?: string;
  onClick: () => void;
}) {
  return (
    <button className="link-row" onClick={onClick}>
      {icon && <span className="icon-tile">{icon}</span>}
      <span>
        <b>{children}</b>
        {sub && <small>{sub}</small>}
      </span>
      <ChevronRight size={18} />
    </button>
  );
}
export function Chart({ points }: { points: any[] }) {
  const max = Math.max(1, ...points.flatMap((x) => [x.ordered, x.bought]));
  const width = 600,
    height = 130;
  const path = (field: string) =>
    points
      .map(
        (x, i) =>
          `${i ? "L" : "M"} ${points.length > 1 ? (i / (points.length - 1)) * width : 0} ${height - (Number(x[field]) / max) * (height - 12)}`,
      )
      .join(" ");
  return (
    <div className="chart">
      <div className="chart-legend">
        <span>
          <i />
          Заказано
        </span>
        <span>
          <i className="green" />
          Выкуплено
        </span>
      </div>
      <svg
        viewBox={`0 0 ${width} ${height + 10}`}
        role="img"
        aria-label="Заказы и выкупы по датам заказов"
      >
        <path
          d={`M0 40H600 M0 85H600 M0 130H600`}
          stroke="#2b343d"
          strokeDasharray="3 5"
          fill="none"
        />
        <path
          d={path("ordered")}
          stroke="#5cb8ff"
          fill="none"
          strokeWidth="2.5"
        />
        <path
          d={path("bought")}
          stroke="#4ccc9c"
          fill="none"
          strokeWidth="2.5"
        />
      </svg>
      <div className="chart-dates">
        <span>{points[0]?.date}</span>
        <span>{points.at(-1)?.date}</span>
      </div>
    </div>
  );
}
export function Trend({ children }: { children: ReactNode }) {
  return (
    <span className="trend">
      <ArrowUpRight size={15} />
      {children}
    </span>
  );
}
