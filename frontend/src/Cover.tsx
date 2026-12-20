/** 前端盖支承位置示意。孔位编号只用于说明工况，不参与选面或求解。 */
export function Cover({ eight }: { eight: boolean }) {
  const holes = Array.from({ length: 8 }, (_, index) => ({
    angle: index * 45,
    label: "H0" + (index + 1),
    active: eight || index % 2 === 0,
  }));
  return (
    <svg
      className="cover"
      role="img"
      aria-label={eight ? "八孔固定示意图" : "四孔固定示意图"}
      viewBox="-238 -178 476 356"
      fill="none"
      strokeLinejoin="round"
    >
      <defs>
        <linearGradient id="alloy" x1="0" x2=".75" y1="0" y2="1">
          <stop stopColor="#fff" />
          <stop offset=".38" stopColor="#dee8ed" />
          <stop offset=".68" stopColor="#c4d2db" />
          <stop offset="1" stopColor="#edf4f7" />
        </linearGradient>
        <linearGradient id="edge" x1=".12" y1="0" x2=".8" y2="1">
          <stop stopColor="#7393a4" />
          <stop offset=".5" stopColor="#a1b8c4" />
          <stop offset="1" stopColor="#fff" />
        </linearGradient>
        <radialGradient id="dish">
          <stop offset=".35" stopColor="#819dab" />
          <stop offset=".63" stopColor="#d9e5eb" />
          <stop offset=".9" stopColor="#b6cbd5" />
          <stop offset="1" stopColor="#819dab" />
        </radialGradient>
        <g id="rib" stroke="#708c9c" strokeWidth=".85">
          <path fill="url(#edge)" d="M-10 -39 L-6 -94 Q0 -101 6 -94 L10 -39Z" />
          <path fill="url(#alloy)" d="M-6 -39 L-3.5 -93 Q0 -96 3.5 -93 L6 -39Z" />
        </g>
      </defs>
      <g stroke="#678598" strokeWidth="1">
        <circle r="124" cy="4" fill="#8ba4b2" />
        <circle r="124" fill="url(#alloy)" />
        <circle r="120" stroke="#fff" />
        <circle r="102" fill="url(#edge)" />
        <circle r="97" fill="url(#dish)" />
        {holes.map(({ angle }) => (
          <g key={angle} transform={`rotate(${angle})`}>
            <use href="#rib" />
            <path d="M-18 -121 L-14 -132 Q0 -147 14 -132 L18 -121" fill="url(#alloy)" />
            <path
              d="M-17 -107 L-15 -121 Q0 -145 15 -121 L17 -107 Q13 -97 6 -96 H-6 Q-13 -97 -17 -107Z"
              fill="url(#edge)"
            />
            <circle cy="-114" r="15.6" fill="url(#alloy)" />
            <g transform="rotate(22.5)">
              <path
                d="M-25 -81 Q0 -93 25 -81 L13 -56 Q0 -62 -13 -56Z"
                stroke="#8aa6b4"
                fill="url(#edge)"
                opacity=".72"
              />
              <path
                d="M-22 -80 Q0 -90 22 -80 L12 -59 Q0 -64 -12 -59Z"
                stroke="#9cb4c0"
                fill="url(#alloy)"
                opacity=".75"
              />
            </g>
          </g>
        ))}
        <circle r="50" fill="url(#edge)" />
        <circle r="46" fill="url(#alloy)" />
        <circle r="42" stroke="#fff" />
        <circle r="33" fill="url(#edge)" />
        <circle r="28" fill="#f3f8fa" />
      </g>
      <g stroke="#6c899a" strokeWidth=".85" strokeDasharray="10 3 2 3" opacity=".65">
        <circle r="114" />
        <path d="M-143 0H143 M0 -143V143" />
      </g>
      {holes.map(({ angle, active, label }) => (
        <g key={angle} transform={`rotate(${angle})`} stroke={active ? "#006b72" : "#778f9e"}>
          <circle cy="-114" r="11.5" fill={active ? "#97dfd6" : "#e2edf1"} strokeWidth="1.6" />
          <circle cy="-114" r="6.8" fill={active ? "#006b72" : "#fff"} />
          {active && (
            <path
              transform={`rotate(${-angle} 0 -114)`}
              d="M-3.4 -114h6.8M0 -117.4v6.8"
              stroke="white"
              strokeWidth="1.2"
            />
          )}
          <path d="M0 -126V-142" strokeWidth="1.2" />
          <g transform={`translate(0 -155) rotate(${-angle})`}>
            <rect
              x="-18"
              y="-10"
              width="36"
              height="20"
              rx="3"
              fill={active ? "#e4f6f3" : "#f5f8fa"}
            />
            <text
              y="4.3"
              fill={active ? "#00636a" : "#607789"}
              stroke="none"
              textAnchor="middle"
              fontWeight="600"
              fontSize="13"
            >
              {label}
            </text>
          </g>
        </g>
      ))}
    </svg>
  );
}
