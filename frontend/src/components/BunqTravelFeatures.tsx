const FEATURES = [
  {
    title: "Travel Insurance",
    subtitle: "Active",
    subtitleColor: "text-bunq-green",
    href: "https://www.bunq.com/en-nl/blog/understanding-how-bunqs-travel-insurance-works",
    icon: (
      <svg viewBox="0 0 56 56" fill="none" xmlns="http://www.w3.org/2000/svg" className="w-12 h-12">
        <circle cx="28" cy="28" r="28" fill="#1A3A5C" />
        {/* Globe */}
        <circle cx="28" cy="28" r="14" fill="#1E6FD9" />
        <ellipse cx="28" cy="28" rx="6" ry="14" fill="none" stroke="#5AABFF" strokeWidth="1.2" />
        <line x1="14" y1="28" x2="42" y2="28" stroke="#5AABFF" strokeWidth="1.2" />
        <line x1="16" y1="22" x2="40" y2="22" stroke="#5AABFF" strokeWidth="1" />
        <line x1="16" y1="34" x2="40" y2="34" stroke="#5AABFF" strokeWidth="1" />
        {/* Shield overlay */}
        <g transform="translate(30, 30)">
          <path d="M13 0L0 4.5V12C0 18.6 5.6 24.8 13 27C20.4 24.8 26 18.6 26 12V4.5L13 0Z"
            fill="#2ECC40" fillOpacity="0.95" transform="scale(0.65) translate(-13,-13)" />
          <path d="M-2 0L5 7L14 -4" stroke="white" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" transform="translate(-0.5, 0.5)" />
        </g>
      </svg>
    ),
  },
  {
    title: "eSIM",
    subtitle: "Inactive",
    subtitleColor: "text-white/40",
    href: "https://www.bunq.com/en-nl/personal-account/banking-features/esim",
    icon: (
      <svg viewBox="0 0 56 56" fill="none" xmlns="http://www.w3.org/2000/svg" className="w-12 h-12">
        <circle cx="28" cy="28" r="28" fill="#2A2A2E" />
        {/* WiFi arcs */}
        <path d="M14 20 Q28 10 42 20" stroke="#6B7280" strokeWidth="2" fill="none" strokeLinecap="round" />
        <path d="M18 24 Q28 16 38 24" stroke="#9CA3AF" strokeWidth="2" fill="none" strokeLinecap="round" />
        <path d="M22 28 Q28 23 34 28" stroke="#D1D5DB" strokeWidth="2" fill="none" strokeLinecap="round" />
        {/* SIM card body */}
        <rect x="20" y="30" width="16" height="20" rx="2.5" fill="#E8A820" />
        <rect x="20" y="30" width="6" height="6" rx="1" fill="#C47F00" />
        {/* Globe on SIM */}
        <circle cx="30" cy="43" r="4" fill="#1E6FD9" />
        <ellipse cx="30" cy="43" rx="2" ry="4" fill="none" stroke="#5AABFF" strokeWidth="0.8" />
        <line x1="26" y1="43" x2="34" y2="43" stroke="#5AABFF" strokeWidth="0.8" />
      </svg>
    ),
  },
  {
    title: "zeroFX",
    subtitle: "0% exchange fees",
    subtitleColor: "text-bunq-accent",
    href: "https://www.bunq.com/en-nl/personal-account/banking-features/zero-fx",
    icon: (
      <svg viewBox="0 0 56 56" fill="none" xmlns="http://www.w3.org/2000/svg" className="w-12 h-12">
        <circle cx="28" cy="28" r="28" fill="#1A1A2E" />
        {/* Circular arrows */}
        <path d="M28 14 A14 14 0 0 1 42 28" stroke="#AAFF00" strokeWidth="2.5" fill="none" strokeLinecap="round" />
        <path d="M28 42 A14 14 0 0 1 14 28" stroke="#AAFF00" strokeWidth="2.5" fill="none" strokeLinecap="round" />
        {/* Arrow heads */}
        <polyline points="39,24 42,28 38,30" stroke="#AAFF00" strokeWidth="2.5" fill="none" strokeLinecap="round" strokeLinejoin="round" />
        <polyline points="17,32 14,28 18,26" stroke="#AAFF00" strokeWidth="2.5" fill="none" strokeLinecap="round" strokeLinejoin="round" />
        {/* "0%" text */}
        <text x="28" y="32" textAnchor="middle" fill="white" fontSize="10" fontWeight="bold" fontFamily="system-ui">0%</text>
      </svg>
    ),
  },
];

export default function BunqTravelFeatures() {
  return (
    <div className="space-y-3">
      <div className="text-[11px] font-semibold tracking-widest text-white/40 uppercase">
        bunq Travel Features
      </div>
      <div className="grid grid-cols-3 gap-3">
        {FEATURES.map((f) => (
          <a
            key={f.title}
            href={f.href}
            target="_blank"
            rel="noopener noreferrer"
            className="group flex flex-col items-center gap-3 rounded-2xl border border-white/[0.08] bg-[rgba(28,28,30,0.78)] p-5 text-center backdrop-blur-md hover:border-white/20 hover:bg-[rgba(40,40,44,0.82)] transition-all duration-200"
          >
            <div className="transition-transform duration-200 group-hover:scale-105">
              {f.icon}
            </div>
            <div>
              <div className="font-bold text-white text-sm leading-tight">{f.title}</div>
              <div className={`text-xs mt-0.5 ${f.subtitleColor}`}>{f.subtitle}</div>
            </div>
          </a>
        ))}
      </div>
    </div>
  );
}
