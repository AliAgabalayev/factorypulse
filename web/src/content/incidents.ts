// Incident copy for the CEO-first flow. MOCK / demo data: every number below comes from
// web/src/mock/kitagawa.mock.json. No money figures anywhere, by design.
// Attribution is not causation: copy says what the data shows, what it does not, and what to check next.

export interface IncidentCopy {
  id: 'mix' | 'cooling' | 'leak' | 'packing';
  title: string;
  where: string;
  teaser: string;
  whyItMatters: string;
  impact: 'yüksək' | 'orta' | 'aşağı';
  status: string;
  estSeconds: number;
  result: {
    headline: string;
    plain: string;
    business: string;
    nextSteps: { action: string; owner: string }[];
    unknowns?: string;
    methodPlain: string;
  };
}

// Ranked by business impact (highest first). Render in this order.
export const incidents: IncidentCopy[] = [
  {
    id: 'mix',
    title: 'Mexaniki emal sexində saatda təxminən 15% az məhsul çıxır',
    where: 'Mexaniki emal sexi',
    teaser: 'İlk baxışda dəzgahlar zəifləyib kimi görünür. Səbəb göründüyü kimi olmaya bilər.',
    whyItMatters: 'İlk sexdəki temp düşüşü sonrakı sexlərə təsir edir. Səbəb ilk baxışda görünməyə bilər.',
    impact: 'yüksək',
    status: 'Məlumat kifayətdir',
    estSeconds: 60,
    result: {
      headline: 'Dəzgahlar yavaşlamayıb. Sex daha uzun emal tələb edən məhsula keçib.',
      plain:
        'Hər üç klapan gövdəsi ayrılıqda təxminən 3,5% daha sürətli emal olunur. Amma sexin iş vaxtı yüksək təzyiqli ' +
        'gövdəyə keçib: payı 20%-dən 39%-ə qalxıb. Bu gövdənin emalı standart gövdədən beş dəfə uzun çəkir ' +
        '(10 dəqiqə və 2 dəqiqə). Ona görə sex bir saatda orta hesabla 18,6 yox, 15,9 ədəd çıxarır.',
      business:
        'Bu, təmir məsələsi deyil, planlama və qiymət məsələsidir. Şimali Avropa ixrac tenderinin sifarişləri sexin ' +
        'vaxtını daha çox tutur. Bu sifarişlərin qiyməti uzun emal vaxtını ödəyirmi, məlumatda görünmür. Bunu satış ' +
        'komandası yoxlamalıdır. Məhsul çeşidi əvvəlki kimi olsaydı, sex indiki sürətlə saatda 19,3 ədəd çıxarardı. ' +
        'Bu, sadə hesablamadır, qənaət vədi deyil.',
      nextSteps: [
        { action: 'Tender qiymətinin yüksək təzyiqli gövdənin uzun emal vaxtını nəzərə alıb-almadığını yoxlayın.', owner: 'Satış' },
        { action: 'Sexin gücünü ədədlə yox, standart emal saatı ilə planlayın; tender sifarişlərini buna görə bölün.', owner: 'Planlama' },
        { action: 'Bu düşüşə görə dəzgahlar üçün təmir kampaniyası açmayın; dəzgahlar sürət itirməyib.', owner: 'Texniki xidmət' },
      ],
      unknowns: 'Tender sifarişlərinin gəlirliliyi və gələcək ayların məhsul çeşidi bu məlumatda yoxdur.',
      methodPlain:
        'Ümumi dəyişikliyi iki hissəyə böldük: hər məhsulun öz sürətindəki dəyişiklik (+0,59 ədəd/saat) və məhsul ' +
        'çeşidinin dəyişməsi (−3,33 ədəd/saat). İkisinin cəmi düşüşə tam bərabərdir. Hər məhsul yaxşılaşıb, cəm isə ' +
        'pisləşib (Kitagawa bölgüsü, Simpson paradoksu yoxlaması).',
    },
  },
  {
    id: 'cooling',
    title: 'CNC dəzgahı 2 daha tez-tez dayanır',
    where: 'Mexaniki emal sexi · CNC dəzgahı 2',
    teaser: 'Dəzgah planlı vaxtın əvvəlkindən xeyli az hissəsində işləyir. Soyutma sistemi üzrə iş əmri hələ açıqdır.',
    whyItMatters: 'Bu, birinci məsələdən ayrıdır. Saatlıq məhsul yalnız dəzgahın işlədiyi vaxtla hesablanır. Dayanma vaxtı hesablamaya daxil deyil.',
    impact: 'yüksək',
    status: 'Məlumat kifayətdir',
    estSeconds: 30,
    result: {
      headline: 'CNC dəzgahı 2 daha çox dayanır; soyutma sistemi üzrə açıq iş əmri ilə üst-üstə düşür.',
      plain:
        'Dəzgahın planlı vaxtın neçə faizində işlək olduğu 91,5%-dən 78%-ə düşüb. Dayanmalar əsasən bu dəzgahdadır. ' +
        'Soyutma sistemi üçün açılmış iş əmri hələ bağlanmayıb.',
      business:
        'Dəzgah dayananda sex sifarişləri vaxtında çatdırmaq üçün ehtiyat saat itirir. Bu, saatlıq tempin 15% ' +
        'düşüşünü izah etmir; ayrıca məsələdir və iş vaxtını azaldır.',
      nextSteps: [
        { action: 'Soyutma sistemi üzrə açıq iş əmrini prioritetləşdirin və bağlayın.', owner: 'Texniki xidmət' },
        { action: 'Təmir bitənə qədər təcili sifarişləri CNC dəzgahı 1-ə yönəldin.', owner: 'Planlama' },
        { action: 'Təmirdən sonra iki həftə işlək vaxtı izləyin və bərpa olunduğunu təsdiqləyin.', owner: 'Texniki xidmət' },
      ],
      unknowns:
        'Dayanmaların soyutmadan qaynaqlandığı birbaşa sübut edilməyib: yalnız açıq iş əmri ilə vaxtca üst-üstə düşür.',
      methodPlain:
        'Hər dəzgahın işlək vaxt payını baza və cari dövrdə müqayisə etdik, sonra dayanma qeydlərini və açıq iş ' +
        'əmrlərini yoxladıq (availability, OEE-nin bir komponenti).',
    },
  },
  {
    id: 'leak',
    title: 'Gecə növbəsində sızma sınağından keçməyən klapanlar artıb',
    where: 'Yığım və sınaq sexi · Sızma sınağı stendi',
    teaser: 'Hər şey bir növbəni göstərir. Amma bu, insan problemi olmaya bilər.',
    whyItMatters: 'Rədlər təkrar iş yaradır. Fərq işlənən materialla bağlı ola bilər.',
    impact: 'orta',
    status: 'Məlumat kifayətdir',
    estSeconds: 35,
    result: {
      headline: 'Rədlər bir möhür dəsti partiyasında cəmlənib, növbədə yox.',
      plain:
        'Şərti qəbul edilmiş bir partiyanın möhür dəstləri ilə yığılan klapanların 9,5%-i sınaqdan keçmir; digər ' +
        'partiyalarda bu göstərici 1,8%-dir. Həmin partiya daha çox gecə növbəsində işlədilib, ona görə növbə ' +
        'günahkar görünürdü.',
      business:
        'Növbəni və ya operatoru cəzalandırmaq bu problemi həll etməz. Partiya istifadədə qalsa, rədlər davam edə bilər.',
      nextSteps: [
        { action: 'Həmin partiyadan qalan möhür dəstlərini karantinə alın.', owner: 'Keyfiyyət' },
        { action: 'Təchizatçı ilə partiyanı və şərti qəbul qərarını nəzərdən keçirin; giriş yoxlamasını gücləndirin.', owner: 'Təchizat' },
        { action: 'Gecə növbəsinə qarşı intizam tədbirini dayandırın, nəticəni növbə ilə bölüşün.', owner: 'İstehsal rəisi' },
      ],
      unknowns: 'Partiyanın niyə zəif olduğu (material, ölçü, saxlanma) bu məlumatdan görünmür; laboratoriya yoxlaması lazımdır.',
      methodPlain:
        'Rəd payını növbə, operator və möhür partiyası üzrə ayrıca hesabladıq və fərqi hansı bölgünün daha yaxşı ' +
        'izah etdiyini yoxladıq. Partiya nəzərə alınanda növbələr arasındakı fərq kiçilir (qarışıq amil yoxlaması).',
    },
  },
  {
    id: 'packing',
    title: 'Qablaşdırma yavaşlayıb',
    where: 'Boya və qablaşdırma sexi · Qablaşdırma məntəqəsi',
    teaser: 'Yavaşlama aydındır, səbəbi hələ yox.',
    whyItMatters: 'Yavaşlama davam etsə, göndərişlər gecikə bilər.',
    impact: 'aşağı',
    status: 'Məlumat natamamdır',
    estSeconds: 20,
    result: {
      headline: 'Səbəb müəyyən edilmədi.',
      plain:
        'Qablaşdırmanın normaya nisbətən sürəti 88%-dən 83%-ə düşüb. Növbə, məhsul (standart və ixrac qablaşdırması) ' +
        'və dayanma qeydləri bu düşüşü etibarlı izah etmir. Səbəb haqqında təxmin irəli sürmürük.',
      business:
        'Səbəb bilinmədən təmirə, avadanlığa və ya kadra qərar vermək tövsiyə olunmur. Əvvəlcə lazımi məlumat toplanmalıdır.',
      nextSteps: [
        { action: 'Qablaşdırma dəzgahının idarəedicisindən (PLC) sürət və dövr vaxtı qeydlərini çıxarın.', owner: 'Texniki xidmət' },
        { action: 'İki həftə ərzində qısa dayanmaları (bir neçə dəqiqəlik) növbə jurnalına yazın.', owner: 'İstehsal rəisi' },
        { action: 'Yeni məlumat gələndə bu araşdırmanı təkrarlayın.', owner: 'Analitika' },
      ],
      unknowns:
        'Lazım olan məlumat: qablaşdırma dəzgahının idarəedicisindən sürət və dövr vaxtı qeydləri, qısa dayanmaların siyahısı.',
      methodPlain:
        'Sürət düşüşünü növbə, məhsul və dayanma qeydləri üzrə böldük. Heç bir bölgü fərqi etibarlı izah etmədiyi üçün ' +
        'sistem nəticə çıxarmaqdan imtina etdi (performance, OEE-nin bir komponenti).',
    },
  },
];

// Where each incident sits in the plant (for the 2D map highlight and the 3D focus). IDs → see glossary.ts.
export const incidentFocus: Record<IncidentCopy['id'], string[]> = {
  mix: ['L1', 'M101', 'M102'],
  cooling: ['L1', 'M102'],
  leak: ['L2', 'M202', 'seal-kit-store'],
  packing: ['L3', 'M302'],
};

// Briefing (home screen) summary. Numbers from the MOCK fixture only.
export interface BriefingKpi {
  label: string;
  before: string;
  now: string;
  verdict: string;
}

export const briefing: { headline: string; period: string; kpis: BriefingKpi[] } = {
  headline:
    'Noyabrda zavod əvvəlki həftələrə nisbətən daha az məhsul çıxarıb: əsas düşüş mexaniki emal sexindədir, daha üç ' +
    'sahədə də diqqət tələb edən dəyişiklik var.',
  period: '2–29 noyabr 2026 · müqayisə: 7 sentyabr – 1 noyabr · Demo · sintetik məlumat',
  kpis: [
    { label: 'Mexaniki emal: saatlıq məhsul', before: '18,6 ədəd', now: '15,9 ədəd', verdict: 'pisləşib' },
    { label: 'CNC dəzgahı 2: işlək vaxt payı', before: '91,5%', now: '78%', verdict: 'pisləşib' },
    { label: 'Mexaniki emal: qüsur payı', before: '1,5%', now: '1,9%', verdict: 'bir az pisləşib' },
    { label: 'Qablaşdırma: normaya nisbətən sürət', before: '88%', now: '83%', verdict: 'pisləşib' },
  ],
};

// Shared UI copy for the v2 flow.
export const uiCopy = {
  briefingSection: 'Auditorun tapdığı məsələlər',
  investigate: 'Araşdır',
  estDuration: (seconds: number) => seconds === 60 ? '~1 dəq' : `~${seconds} saniyə`,
  investigated: 'Araşdırıldı',
  openResult: 'Nəticəni aç',
  back: 'Geri: bütün məsələlər',
  skip: 'Nəticəyə keç',
  businessMeaning: 'Biznes üçün nə deməkdir',
  nextSteps: 'Növbəti addımlar',
  unknowns: 'Nə bilinmir',
  showEvidence: 'Elmi sübutları göstər',
  exportTech: 'Hesabatı yüklə',
  exportFormat: 'Texniki komanda üçün · HTML, PDF kimi çap olunur',
  exportDone: 'Hesabat yükləndi (.html). Çap edib PDF kimi də saxlaya bilərsiniz.',
  abstainBadge: 'Səbəb müəyyən edilmədi',
  demoTag: 'Demo · sintetik məlumat',
  emptyIncidents: 'Bu dövr üçün diqqət tələb edən məsələ tapılmadı.',
  noData: 'Məlumat yüklənmədi. Səhifəni yeniləyin və ya texniki komandaya müraciət edin.',
  scene3dUnavailable: '3D görünüş bu cihazda açılmadı. Araşdırma addımları aşağıda göstərilir.',
  impactLabel: 'Təsir',
} as const;
