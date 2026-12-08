import React, { useEffect, useMemo, useState } from "react";

export interface PaletteCommand { id: string; slash: string; label: string; hint: string; run: () => void; }

export const CommandPalette: React.FC<{ open: boolean; commands: PaletteCommand[]; onClose: () => void }> = ({ open, commands, onClose }) => {
  const [query, setQuery] = useState("");
  const [activeIndex, setActiveIndex] = useState(0);
  const filtered = useMemo(() => { const q = query.trim().toLowerCase(); return q ? commands.filter((c) => c.label.toLowerCase().includes(q) || c.slash.toLowerCase().includes(q) || c.hint.toLowerCase().includes(q)) : commands; }, [commands, query]);
  useEffect(() => { setActiveIndex(0); }, [query, open]);
  if (!open) return null;
  const execute = (cmd: PaletteCommand) => { cmd.run(); setQuery(""); onClose(); };
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center bg-slate-950/75 pt-24 backdrop-blur-sm" onClick={onClose}>
      <div role="dialog" aria-label="Arison Command Palette" className="w-full max-w-lg overflow-hidden rounded-xl border border-slate-700 bg-slate-900 shadow-2xl" onClick={(e) => e.stopPropagation()}>
        <input autoFocus value={query} onChange={(e) => setQuery(e.target.value)} onKeyDown={(e) => { if (e.key === "Escape") onClose(); else if (e.key === "ArrowDown") { e.preventDefault(); setActiveIndex((i) => Math.min(i + 1, Math.max(0, filtered.length - 1))); } else if (e.key === "ArrowUp") { e.preventDefault(); setActiveIndex((i) => Math.max(i - 1, 0)); } else if (e.key === "Enter" && filtered[activeIndex]) { e.preventDefault(); execute(filtered[activeIndex]); } }} placeholder="Type /goal, /reflect, /restrict 0|1|2, /stop, /coder..." className="w-full border-b border-slate-800 bg-slate-900 px-4 py-3 text-sm text-slate-100 focus:outline-none" />
        <ul className="max-h-72 overflow-y-auto p-2">
          {filtered.map((cmd, idx) => (
            <li key={cmd.id}><button type="button" onClick={() => execute(cmd)} className={`flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-xs ${idx === activeIndex ? "bg-indigo-600/30 text-white" : "text-slate-300 hover:bg-slate-800"}`}><div><span className="font-mono font-semibold text-indigo-300">{cmd.slash}</span><span className="ml-2 font-medium">{cmd.label}</span></div><span className="text-[11px] text-slate-400">{cmd.hint}</span></button></li>
          ))}
        </ul>
      </div>
    </div>
  );
};
