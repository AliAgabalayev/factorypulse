const AZ_TRANSLIT: Readonly<Record<string, string>> = {
  'ə': 'e', 'Ə': 'E',
  'ğ': 'g', 'Ğ': 'G',
  'ı': 'i', 'İ': 'I',
  'ö': 'o', 'Ö': 'O',
  'ş': 's', 'Ş': 'S',
  'ü': 'u', 'Ü': 'U',
  'ç': 'c', 'Ç': 'C',
};

function slugifyTitle(raw: string): string {
  const ascii = raw.replace(/[əƏğĞıİöÖşŞüÜçÇ]/gu, ch => AZ_TRANSLIT[ch] ?? ch);
  const slug = ascii
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '')
    .slice(0, 48)
    .replace(/_+$/g, '');
  return slug || 'hesabat';
}

function buildClone(sheet: HTMLElement): { host: HTMLElement; clone: HTMLElement; isDemo: boolean } {
  const isDemo = sheet.dataset.demo === 'true' || Boolean(sheet.querySelector('[data-demo-label], .ceo-demo-badge'));
  const host = document.createElement('div');
  host.className = 'ceo-pdf-sandbox';
  host.setAttribute('aria-hidden', 'true');
  host.style.cssText = [
    'position: fixed',
    'left: -10000px',
    'top: 0',
    'width: 794px',
    'background: #f6f4ef',
    'color: #181b1e',
    'padding: 20px 24px',
    'z-index: -1',
    'pointer-events: none',
  ].join(';');

  const clone = sheet.cloneNode(true) as HTMLElement;
  clone.classList.add('ceo-sheet--pdf');
  for (const node of clone.querySelectorAll('[data-pdf-exclude]')) node.remove();
  for (const node of clone.querySelectorAll('[id]')) node.removeAttribute('id');
  for (const details of clone.querySelectorAll<HTMLDetailsElement>('details')) details.open = true;

  host.append(clone);
  document.body.append(host);
  return { host, clone, isDemo };
}

function createFooterNode(host: HTMLElement, isDemo: boolean): HTMLElement {
  const footer = document.createElement('div');
  footer.className = 'ceo-pdf-footer-strip';
  footer.style.cssText = [
    'margin-top: 16px',
    'padding-top: 8px',
    'border-top: 1px solid #181b1e',
    'display: flex',
    'justify-content: space-between',
    'gap: 12px',
    'font: 500 11px/1.3 "JetBrains Mono", ui-monospace, monospace',
    'color: #474e56',
    'background: #f6f4ef',
  ].join(';');
  const left = document.createElement('span');
  left.textContent = 'Atribusiya səbəbiyyət deyil · FactoryPulse';
  footer.append(left);
  if (isDemo) {
    const right = document.createElement('span');
    right.textContent = 'Demo · sintetik məlumat';
    right.style.color = '#6e4115';
    footer.append(right);
  }
  host.append(footer);
  return footer;
}

export async function exportSheetToPdf(sheet: HTMLElement): Promise<void> {
  const { host, clone, isDemo } = buildClone(sheet);
  try {
    if (document.fonts?.ready) {
      await document.fonts.ready.catch(() => undefined);
    }

    const [{ jsPDF }, html2canvasModule] = await Promise.all([
      import('jspdf'),
      import('html2canvas'),
    ]);
    const html2canvas = html2canvasModule.default;

    const canvas = await html2canvas(clone, {
      scale: 2,
      useCORS: true,
      backgroundColor: '#f6f4ef',
      logging: false,
      windowWidth: 794,
    });

    const footerNode = isDemo ? createFooterNode(host, true) : null;
    const footerCanvas = footerNode
      ? await html2canvas(footerNode, {
          scale: 2,
          useCORS: true,
          backgroundColor: '#f6f4ef',
          logging: false,
          windowWidth: 794,
        })
      : null;

    const pdf = new jsPDF({ orientation: 'portrait', unit: 'mm', format: 'a4' });
    const pageWidth = pdf.internal.pageSize.getWidth();
    const pageHeight = pdf.internal.pageSize.getHeight();
    const marginX = 12;
    const marginTop = 12;
    const footerHeightMm = footerCanvas ? (footerCanvas.height / footerCanvas.width) * (pageWidth - marginX * 2) : 0;
    const marginBottom = footerCanvas ? Math.max(16, footerHeightMm + 8) : 12;
    const usableWidth = pageWidth - marginX * 2;
    const usableHeight = pageHeight - marginTop - marginBottom;

    const mmPerPx = usableWidth / canvas.width;
    const pageSlicePx = Math.max(1, Math.floor(usableHeight / mmPerPx));
    const footerImg = footerCanvas ? footerCanvas.toDataURL('image/png') : null;

    let offsetY = 0;
    let pageIndex = 0;
    while (offsetY < canvas.height) {
      if (pageIndex > 0) pdf.addPage();
      const sliceHeight = Math.min(pageSlicePx, canvas.height - offsetY);
      const sliceCanvas = document.createElement('canvas');
      sliceCanvas.width = canvas.width;
      sliceCanvas.height = sliceHeight;
      const ctx = sliceCanvas.getContext('2d');
      if (!ctx) throw new Error('Canvas 2D context unavailable');
      ctx.fillStyle = '#f6f4ef';
      ctx.fillRect(0, 0, sliceCanvas.width, sliceCanvas.height);
      ctx.drawImage(canvas, 0, offsetY, canvas.width, sliceHeight, 0, 0, canvas.width, sliceHeight);

      const sliceMmHeight = sliceHeight * mmPerPx;
      pdf.addImage(sliceCanvas.toDataURL('image/jpeg', 0.82), 'JPEG', marginX, marginTop, usableWidth, sliceMmHeight);

      if (footerImg && footerHeightMm > 0) {
        pdf.addImage(footerImg, 'PNG', marginX, pageHeight - footerHeightMm - 6, usableWidth, footerHeightMm);
      }

      offsetY += sliceHeight;
      pageIndex += 1;
    }

    const title = sheet.dataset.incidentTitle || sheet.querySelector('#verdict-title')?.textContent || 'hesabat';
    pdf.save(`FactoryPulse_${slugifyTitle(title)}.pdf`);
  } finally {
    host.remove();
  }
}

let installed = false;

async function handlePdfClick(event: MouseEvent): Promise<void> {
  if (!(event.target instanceof Element)) return;
  const button = event.target.closest<HTMLButtonElement>('[data-action="pdf"]');
  if (!button || button.disabled) return;

  const sheet = button.closest<HTMLElement>('.ceo-sheet') ?? document.querySelector<HTMLElement>('.ceo-sheet');
  if (!sheet) {
    window.print();
    return;
  }

  const originalHtml = button.innerHTML;
  button.disabled = true;
  button.setAttribute('aria-busy', 'true');
  button.textContent = 'PDF hazırlanır…';

  const statusEl = sheet.querySelector<HTMLElement>('.export-status');
  try {
    await exportSheetToPdf(sheet);
    if (statusEl) statusEl.textContent = 'PDF hesabat yükləndi.';
  } catch (error) {
    console.warn('PDF generation failed; falling back to window.print().', error);
    window.print();
  } finally {
    button.innerHTML = originalHtml;
    button.disabled = false;
    button.removeAttribute('aria-busy');
  }
}

export function installPdfExport(): void {
  if (installed || typeof document === 'undefined') return;
  installed = true;
  document.addEventListener('click', event => {
    void handlePdfClick(event);
  });
}
