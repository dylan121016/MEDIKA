// Synthetic document pictures for the mock viewer. Drawn, not scanned; nobody real.

export function labPreviewSvg(fileId: string): string {
  const lab = fileId.includes("labcorp") ? "LabCorp" : fileId.includes("menon") ? "Menon Endocrine Clinic" : "Quest Diagnostics";
  const rows = [
    ["LDL cholesterol", "118", "mg/dL", "&lt; 100", "H"],
    ["HDL cholesterol", "64", "mg/dL", "&gt; 40", ""],
    ["Total cholesterol", "196", "mg/dL", "&lt; 200", ""],
    ["Hemoglobin", "12.6", "g/dL", "12.0 - 15.5", ""],
    ["Ferritin", "31", "ng/mL", "15 - 150", ""],
    ["Vitamin D, 25-OH", "34", "ng/mL", "30 - 100", ""],
  ];
  const lines = rows
    .map(
      (r, i) => `<g transform="translate(60 ${330 + i * 44})" font-size="17">
  <text x="0" y="0">${r[0]}</text><text x="330" y="0" font-weight="${r[4] ? 700 : 400}">${r[1]} ${r[4]}</text>
  <text x="430" y="0" fill="#555">${r[2]}</text><text x="560" y="0" fill="#555">${r[3]}</text></g>`,
    )
    .join("");
  return `<svg xmlns="http://www.w3.org/2000/svg" width="816" height="1056" viewBox="0 0 816 1056" font-family="Helvetica, Arial, sans-serif">
<rect width="816" height="1056" fill="#fdfdfb"/>
<text x="60" y="90" font-size="30" font-weight="700" fill="#222">${lab}</text>
<text x="60" y="122" font-size="15" fill="#555">Patient report. Synthetic sample for development.</text>
<line x1="60" y1="150" x2="756" y2="150" stroke="#999"/>
<g font-size="15" fill="#333"><text x="60" y="186">Patient: SAMPLE, PATIENT</text><text x="440" y="186">Collected: 11/20/2026 07:42</text>
<text x="60" y="212">DOB: 01/01/1980</text><text x="440" y="212">Reported: 11/21/2026 06:10</text>
<text x="60" y="238">Ordering: Dr. Sample</text><text x="440" y="238">Fasting: Yes</text></g>
<rect x="60" y="270" width="696" height="34" fill="#eee"/>
<g font-size="14" font-weight="700" fill="#333"><text x="70" y="292">TEST</text><text x="390" y="292">RESULT</text><text x="490" y="292">UNITS</text><text x="620" y="292">REFERENCE</text></g>
<g fill="#222">${lines}</g>
<line x1="60" y1="620" x2="756" y2="620" stroke="#ccc"/>
<text x="60" y="660" font-size="14" fill="#666">H = above reference range. L = below reference range.</text>
<text x="60" y="1000" font-size="12" fill="#888">Page 1 of 1</text>
</svg>`;
}

export function xrayPreviewSvg(): string {
  return `<svg xmlns="http://www.w3.org/2000/svg" width="900" height="1000" viewBox="0 0 900 1000">
<defs>
<radialGradient id="lungL" cx="0.5" cy="0.45" r="0.6"><stop offset="0" stop-color="#1b1b1b"/><stop offset="0.8" stop-color="#2c2c2c"/><stop offset="1" stop-color="#6a6a6a"/></radialGradient>
<radialGradient id="body" cx="0.5" cy="0.5" r="0.7"><stop offset="0" stop-color="#8a8a8a"/><stop offset="1" stop-color="#3a3a3a"/></radialGradient>
<linearGradient id="spine" x1="0" x2="1"><stop offset="0" stop-color="#9a9a9a"/><stop offset="0.5" stop-color="#d8d8d8"/><stop offset="1" stop-color="#9a9a9a"/></linearGradient>
</defs>
<rect width="900" height="1000" fill="#0c0c0c"/>
<path d="M150 980 C130 600 170 300 330 180 L570 180 C730 300 770 600 750 980 Z" fill="url(#body)"/>
<path d="M260 300 C210 420 200 640 230 840 C320 870 390 850 420 800 L420 300 C380 250 300 250 260 300Z" fill="url(#lungL)"/>
<path d="M640 300 C690 420 700 640 670 840 C580 870 510 850 480 800 L480 300 C520 250 600 250 640 300Z" fill="url(#lungL)"/>
<rect x="425" y="160" width="50" height="820" rx="18" fill="url(#spine)" opacity="0.8"/>
<ellipse cx="500" cy="690" rx="120" ry="110" fill="#b5b5b5" opacity="0.55"/>
<g stroke="#bdbdbd" stroke-width="10" fill="none" opacity="0.5">
<path d="M420 330 C330 320 260 360 230 420"/><path d="M420 400 C330 390 250 430 220 500"/><path d="M420 470 C330 460 245 500 215 580"/><path d="M420 540 C330 530 245 570 220 650"/>
<path d="M480 330 C570 320 640 360 670 420"/><path d="M480 400 C570 390 650 430 680 500"/><path d="M480 470 C570 460 655 500 685 580"/><path d="M480 540 C570 530 655 570 680 650"/></g>
<text x="40" y="60" fill="#e6e6e6" font-family="Helvetica, Arial" font-size="26">R</text>
<text x="40" y="970" fill="#9a9a9a" font-family="Helvetica, Arial" font-size="16">Synthetic image for development</text>
</svg>`;
}
