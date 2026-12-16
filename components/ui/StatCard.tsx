interface StatCardProps {
  value: string;
  label: string;
}

export default function StatCard({ value, label }: StatCardProps) {
  return (
    <div className="text-center">
      <p className="text-[40px] md:text-[52px] font-bold text-[var(--primary-text)] tracking-tight leading-none">
        {value}
      </p>
      <p className="text-[12px] text-[var(--secondary-text)] mt-2 tracking-wide uppercase">
        {label}
      </p>
    </div>
  );
}
