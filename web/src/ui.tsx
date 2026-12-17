import { ReactNode, useState, useEffect, useRef } from "react";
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
  const [cursor,setCursor] = useState<{x:number;y:number} | null>(null);
  const chart = useRef<HTMLDivElement>(null);
  const last = points.length - 1;
  const max = Math.max(1,...points.flatMap(p=>[p.ordered,p.bought]));
  const xAt = (i:number) => last > 0 ? i / last : 0.5;
  const yAt = (amount:number) => 1 - amount / max;
  const path = (key:string) => points.map((p,i)=>
    (i ? "L" : "M") + xAt(i)*600 + " " + yAt(p[key])*140).join(" ");
  const index = Math.round((cursor?.x ?? 0)*last);
  const day = cursor && points[index];
  const format = (v:number) => (v/100).toLocaleString("ru-RU",{maximumFractionDigits:2})+" ₽";
  useEffect(()=>setCursor(null),[points]);
  useEffect(()=>{
    function clear(e:PointerEvent) {
      if (!chart.current?.contains(e.target as Node)) setCursor(null);
    }
    document.addEventListener("pointerdown",clear);
    return ()=>document.removeEventListener("pointerdown",clear);
  },[]);
  function point(e:React.PointerEvent<SVGSVGElement>) {
    const rect=e.currentTarget.getBoundingClientRect();
    const clamp=(n:number)=>Math.max(0,Math.min(1,n));
    setCursor({x:clamp((e.clientX-rect.left)/rect.width),y:clamp((e.clientY-rect.top)/rect.height)});
  }
  if (!points.length) return null;
  return (
    <div className="chart" ref={chart}>
      <div className="chart-legend">
        <span><i/>Заказано<b>{day && format(day.ordered)}</b></span>
        <span><i className="green"/>Выкуплено<b>{day && format(day.bought)}</b></span>
      </div>
      <div className="chart-plot">
        <svg viewBox="0 0 600 140" preserveAspectRatio="none" tabIndex={0}
          role="slider" aria-label="Заказы и выкупы по датам заказов"
          aria-valuemin={0} aria-valuemax={last} aria-valuenow={index}
          aria-valuetext={day ? day.date + ", заказано " + rub(day.ordered) + ", выкуплено " + rub(day.bought) : points[0].date}
          onPointerDown={point}
          onPointerMove={e=>{if(e.pointerType==="mouse"||e.buttons) point(e);}}
          onPointerLeave={e=>{if(e.pointerType==="mouse") setCursor(null);}}
          onPointerCancel={()=>setCursor(null)} onBlur={()=>setCursor(null)}
          onKeyDown={e=>{
            if(e.key==="Escape") setCursor(null);
            if(!["ArrowLeft","ArrowRight","Home","End"].includes(e.key)) return;
            e.preventDefault();
            const i=e.key==="Home"?0:e.key==="End"?last:Math.max(0,Math.min(last,index+(e.key==="ArrowLeft"?-1:1)));
            setCursor({x:xAt(i),y:yAt(points[i].ordered)});
          }}>
          <path d="M0 35H600 M0 70H600 M0 105H600 M0 140H600" stroke="#33414d" strokeDasharray="3 5"/>
          {["ordered","bought"].map((key,i)=>
            <path key={key} d={path(key)} stroke={i?"#4ccc9c":"#5cb8ff"} fill="none"
              vectorEffect="non-scaling-stroke" strokeWidth="1.6" strokeLinejoin="round"/>)}
        </svg>
        {(day || last===0) && ["ordered","bought"].map((key,i)=>
          <i key={key} className="chart-dot" style={{left:xAt(index)*100+"%",top:yAt(points[index][key])*100+"%",background:i?"var(--green)":"var(--blue)"}}/>)}
        {cursor && day && <div className="crosshair" style={{"--cx":cursor.x*100+"%","--cy":cursor.y*100+"%"} as React.CSSProperties}>
          <span className="axis-value" style={cursor.x<0.45?{right:0}:{left:0}}>{format(Math.round(max*(1-cursor.y)))}</span>
          <span className="axis-day">{day.date.split("-").reverse().join(".")}</span>
        </div>}
      </div>
      <div className="chart-dates" style={{visibility:day?"hidden":"visible"}}>
        <span>{points[0].date.split("-").reverse().join(".")}</span>
        {last>0 && <span>{points[last].date.split("-").reverse().join(".")}</span>}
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
