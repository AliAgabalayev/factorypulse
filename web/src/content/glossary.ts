// Plain-language naming layer. Az labels first; IDs only as muted secondary tags.
// Entity IDs come from web/public/data/plant.json and data/synthetic/kaspia_v1 (SYNTHETIC demo plant).
// Technical terms (OEE, Kitagawa, SKU, ...) appear only in `note`, never in `label`/`short`.

export type GlossaryKind = 'line' | 'machine' | 'product' | 'zone' | 'kpi' | 'method';

export interface GlossaryEntry {
  label: string;
  short: string;
  kind: GlossaryKind;
  note?: string;
}

export const glossary: Record<string, GlossaryEntry> = {
  // Sexlər (lines)
  L1: { label: 'Mexaniki emal sexi', short: 'Mexaniki emal', kind: 'line', note: 'L1 · iki CNC dəzgahı paralel işləyir; klapan gövdələri burada emal olunur' },
  L2: { label: 'Yığım və sınaq sexi', short: 'Yığım və sınaq', kind: 'line', note: 'L2 · yığım məntəqəsi → ara rəf → sızma sınağı stendi' },
  L3: { label: 'Boya və qablaşdırma sexi', short: 'Boya və qablaşdırma', kind: 'line', note: 'L3 · finishing: toz boya xətti → bərkimə rəfləri → qablaşdırma' },

  // Dəzgahlar (machines)
  M101: { label: 'CNC dəzgahı 1', short: 'CNC 1', kind: 'machine', note: 'M101 · cnc_centre, mexaniki emal sexi' },
  M102: { label: 'CNC dəzgahı 2', short: 'CNC 2', kind: 'machine', note: 'M102 · cnc_centre, mexaniki emal sexi' },
  M201: { label: 'Yığım məntəqəsi', short: 'Yığım', kind: 'machine', note: 'M201 · assembly_cell; möhür dəstləri buraya verilir' },
  M202: { label: 'Sızma sınağı stendi', short: 'Sızma sınağı', kind: 'machine', note: 'M202 · hydro_test_rig, hidravlik təzyiq sınağı' },
  M301: { label: 'Toz boya xətti', short: 'Boya xətti', kind: 'machine', note: 'M301 · powder_coat_line' },
  M302: { label: 'Qablaşdırma məntəqəsi', short: 'Qablaşdırma', kind: 'machine', note: 'M302 · pack_station' },

  // Məhsullar (products; "SKU" only in notes)
  'VB-STD': { label: 'Standart klapan gövdəsi', short: 'Standart gövdə', kind: 'product', note: 'SKU VB-STD · DN50, tökmə latun, 16 bar; ideal emal 2 dəq' },
  'VB-MED': { label: 'Flanşlı klapan gövdəsi', short: 'Flanşlı gövdə', kind: 'product', note: 'SKU VB-MED · DN80, karbon polad, 40 bar; ideal emal 4 dəq' },
  'VB-HPX': { label: 'Yüksək təzyiqli klapan gövdəsi', short: 'Yüksək təzyiqli gövdə', kind: 'product', note: 'SKU VB-HPX · DN50, ərinti döymə, 250 bar; ideal emal 10 dəq' },
  'AS-STD': { label: 'Standart kürəvi klapan (yığılmış)', short: 'Standart klapan', kind: 'product', note: 'SKU AS-STD · DN50, 16 bar, təzyiq sınağından keçir' },
  'AS-HPX': { label: 'Yüksək təzyiqli kürəvi klapan (yığılmış)', short: 'Yüksək təzyiqli klapan', kind: 'product', note: 'SKU AS-HPX · DN50, 160 bar, təzyiq sınağından keçir' },
  'PK-STD': { label: 'Boyanmış klapan, standart qablaşdırma', short: 'Standart qablaşdırma', kind: 'product', note: 'SKU PK-STD · toz boyalı, 16 bar' },
  'PK-EXP': { label: 'Boyanmış klapan, ixrac qablaşdırması', short: 'İxrac qablaşdırması', kind: 'product', note: 'SKU PK-EXP · toz boyalı, 40 bar' },

  // Sahələr və ara anbarlar (zones / buffers)
  'raw-stock': { label: 'Xammal anbarı', short: 'Xammal', kind: 'zone', note: 'raw-stock · axının başlanğıcı' },
  'wip-rack': { label: 'Yığım ilə sınaq arasındakı rəf', short: 'Ara rəf', kind: 'zone', note: 'wip-rack · buffer, M201 → M202' },
  'cure-rack': { label: 'Boyanın bərkimə rəfləri', short: 'Bərkimə rəfi', kind: 'zone', note: 'cure-rack · buffer, M301 → M302' },
  'seal-kit-store': { label: 'Möhür dəstləri anbarı', short: 'Möhür anbarı', kind: 'zone', note: 'seal-kit-store · yığım məntəqəsini (M201) təchiz edir' },
  shipping: { label: 'Göndəriş meydançası', short: 'Göndəriş', kind: 'zone', note: 'shipping · axının sonu' },

  // Göstəricilər (KPIs)
  units_per_run_hour: { label: 'Bir iş saatında hazırlanan məhsul', short: 'Saatlıq məhsul', kind: 'kpi', note: 'units per run hour = cəm ədəd ÷ cəm iş saatı (cəmlərin nisbəti, orta nisbət deyil); yüksək olması yaxşıdır' },
  availability: { label: 'Dəzgahın işlək vaxt payı', short: 'İşlək vaxt', kind: 'kpi', note: 'Availability (OEE komponenti) = işlədiyi vaxt ÷ planlı vaxt; yüksək olması yaxşıdır' },
  scrap_rate: { label: 'Brak payı', short: 'Brak', kind: 'kpi', note: 'scrap rate = cəm brak ÷ cəm istehsal; aşağı olması yaxşıdır' },
  performance: { label: 'Normaya nisbətən sürət', short: 'Sürət', kind: 'kpi', note: 'Performance (OEE komponenti) = ideal dövr vaxtı × ədəd ÷ iş vaxtı; yüksək olması yaxşıdır' },

  // Metodlar (methods; shown only in the evidence drawer)
  kitagawa: { label: 'Dəyişikliyin sürət və çeşid hissələrinə bölünməsi', short: 'Sürət və çeşid bölgüsü', kind: 'method', note: 'Kitagawa dekompozisiyası: cəm dəyişiklik = məhsul daxilində sürət effekti + məhsul çeşidi (mix) effekti, qalıqsız' },
  lmdi: { label: 'Bir-birinə vurulan amillər üzrə bölgü', short: 'Amillər üzrə bölgü', kind: 'method', note: 'LMDI-I: OEE kimi hasil şəklində göstəricini (işlək vaxt × sürət × keyfiyyət) qalıqsız amillərə bölür' },
  simpson: { label: 'Hissələr yaxşılaşıb, cəm pisləşib yoxlaması', short: 'Hissə–cəm ziddiyyəti', kind: 'method', note: 'Simpson paradoksu: hər seqment yaxşılaşa, cəm isə çəkilərin dəyişməsi səbəbindən pisləşə bilər' },
};

/** Human label for an ID; unknown IDs fall back to the ID itself (dataset may change). */
export function humanLabel(id: string, form: 'label' | 'short' = 'label'): string {
  const entry = glossary[id];
  return entry ? entry[form] : id;
}
