import {
  Archive,
  ArrowLeft,
  Calendar,
  Check,
  Download,
  ExternalLink,
  FileText,
  Files,
  Globe2,
  Image as ImageIcon,
  Link2,
  Pencil,
  RefreshCw,
  RotateCcw,
  Star,
  Trash2,
  X,
} from 'lucide-react';
import { FormEvent, useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useLibraryStore } from '../store/libraryStore';
import ConfirmDialog from './ConfirmDialog';
import AISuggestionsPanel from './AISuggestionsPanel';
import TagPicker from './TagPicker';
import MemoryConnectionsPanel from './MemoryConnectionsPanel';

const icons = { link: Link2, screenshot: ImageIcon, text: FileText, document: Files };
type DetailConfirmation = 'favorite' | 'archive' | 'delete' | null;

export default function ItemDetailPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const store = useLibraryStore();
  const item = store.items.find((record) => record.id === id);
  const [editing, setEditing] = useState(false);
  const [title, setTitle] = useState('');
  const [notes, setNotes] = useState('');
  const [categoryId, setCategoryId] = useState('');
  const [tagNames, setTagNames] = useState<string[]>([]);
  const [confirmation, setConfirmation] = useState<DetailConfirmation>(null);
  const [busy, setBusy] = useState(false);
  const initialize = store.initialize;
  const processingActive = Boolean(item && ['pending', 'processing'].includes(item.processing_status));

  useEffect(() => {
    if (!processingActive) return;
    const timer = window.setInterval(() => void initialize(true), 3000);
    return () => window.clearInterval(timer);
  }, [initialize, processingActive]);

  useEffect(() => {
    if (!item) return;
    const meta = item.metadata ?? {};
    const analysis = meta.analysis as { enrichment_errors?: string[] } | undefined;
    const imageMeta = meta.image_analysis as { warnings?: string[]; vision?: { provider?: string; model?: string; status?: string } } | undefined;
    const enrichment = meta.enrichment as {
      provider?: string;
      model?: string;
      usage?: { input_tokens?: number | null; output_tokens?: number | null; total_tokens?: number | null };
    } | undefined;
    const allErrors = [
      ...(Array.isArray(analysis?.enrichment_errors) ? analysis.enrichment_errors : []),
      ...(Array.isArray(imageMeta?.warnings) ? imageMeta.warnings : []),
      item.analysis_error || '',
      item.processing_error || '',
    ].filter(Boolean);
    const exhausted = allErrors.some((entry) =>
      /rate_limit|budget_exceeded|resource_exhausted|quota|429/i.test(entry),
    );
    const authError = allErrors.some((entry) =>
      /authentication|authorization|401|403/i.test(entry),
    );
    const usedGemini =
      enrichment?.provider === 'gemini' ||
      imageMeta?.vision?.provider === 'gemini' ||
      meta.ocr_engine === 'gemini' ||
      meta.extraction_engine === 'gemini' ||
      allErrors.some((entry) => entry.toLowerCase().includes('gemini'));

    console.log('[Gemini Token Check]', {
      itemId: item.id,
      usedGemini,
      tokensExhausted: exhausted,
      authError,
      status: exhausted ? 'EXHAUSTED' : authError ? 'AUTH_ERROR' : usedGemini ? 'OK' : 'NOT_USED',
      provider: enrichment?.provider ?? imageMeta?.vision?.provider ?? meta.ocr_engine ?? meta.extraction_engine ?? 'none',
      model: enrichment?.model ?? imageMeta?.vision?.model ?? null,
      tokenUsage: enrichment?.usage ?? null,
      errors: allErrors,
    });
  }, [item]);

  if (store.isLoading && !store.initialized) {
    return <div className="page"><section className="empty-state" aria-label="Loading item"><span className="brand-loader" /></section></div>;
  }

  if (!item) {
    return (
      <div className="page detail-page">
        <Link to="/" className="back-link"><ArrowLeft size={17} /> Library</Link>
        <section className="empty-state"><h1>Item not found</h1></section>
      </div>
    );
  }

  const TypeIcon = icons[item.type];
  const category = store.categories.find((record) => record.id === item.category_id);
  const previewUrl = item.metadata?.preview_url as string | undefined;
  const documentAsset = item.type === 'document' ? item.assets[0] : undefined;
  const detailedSummary = (item.metadata?.enrichment as { detailed_summary?: string | null } | undefined)?.detailed_summary;
  const imageAnalysis = item.metadata?.image_analysis as
    | { objects?: unknown; stages?: { ocr?: string; vision?: string } }
    | undefined;

  const beginEditing = () => {
    setTitle(item.title ?? '');
    setNotes(item.notes ?? '');
    setCategoryId(item.category_id ?? '');
    setTagNames(item.tags.map((tag) => tag.name));
    setEditing(true);
  };

  const save = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    try {
      await store.updateItem(item.id, {
        expected_revision: item.revision,
        title: title || null,
        notes: notes || null,
        category_id: categoryId || null,
        tags: tagNames,
      });
      setEditing(false);
    } finally {
      setBusy(false);
    }
  };

  const confirmAction = async () => {
    setBusy(true);
    try {
      if (confirmation === 'favorite') await store.toggleFavorite(item.id);
      if (confirmation === 'archive') await store.toggleArchive(item.id);
      if (confirmation === 'delete') {
        await store.deleteItem(item.id);
        navigate('/');
      }
      setConfirmation(null);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="page detail-page">
      <Link to={item.is_archived ? '/archive' : '/'} className="back-link">
        <ArrowLeft size={17} /> Back
      </Link>
      <header className="detail-header">
        <div>
          <span className={`type-label ${item.type}`}><TypeIcon size={14} /> {item.type}</span>
          <h1>{item.title || item.source_domain || 'Untitled capture'}</h1>
          <div className="detail-subline">
            <span><Calendar size={15} /> {new Date(item.created_at).toLocaleDateString()}</span>
            {item.source_domain && <span><Globe2 size={15} /> {item.source_domain}</span>}
            {category && <span className="category-dot"><i style={{ background: category.color }} />{category.name}</span>}
          </div>
        </div>
        <div className="detail-actions">
          <button
            className={`icon-button${item.is_favorite ? ' selected' : ''}`}
            type="button"
            onClick={() => setConfirmation('favorite')}
            title={item.is_favorite ? 'Remove from favorites' : 'Add to favorites'}
          >
            <Star size={19} fill={item.is_favorite ? 'currentColor' : 'none'} />
          </button>
          <button className="button secondary" type="button" onClick={beginEditing}>
            <Pencil size={17} /> Edit
          </button>
          {previewUrl && (
            <a
              className="button secondary"
              href={previewUrl}
              download={item.assets[0]?.original_filename || `${item.title || 'image'}.png`}
              title="Download image or document"
            >
              <Download size={17} /> Download
            </a>
          )}
          {item.url && (
            <a className="button primary" href={item.url} target="_blank" rel="noreferrer">
              Open <ExternalLink size={17} />
            </a>
          )}
        </div>
      </header>

      <div className="detail-layout">
        <article className="detail-content">
          {item.type === 'screenshot' && previewUrl && (
            <figure className="detail-image">
              <img src={previewUrl} alt={`Captured screen: ${item.title || 'Untitled capture'}`} />
              <div style={{ marginTop: '10px', display: 'flex', justifyContent: 'flex-end' }}>
                <a
                  className="button secondary"
                  href={previewUrl}
                  download={item.assets[0]?.original_filename || `${item.title || 'screenshot'}.png`}
                >
                  <Download size={16} /> Download Full Image
                </a>
              </div>
            </figure>
          )}
          {documentAsset && (
            <section className="content-section" style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '12px' }}>
              <div>
                <span className="section-label">Uploaded document</span>
                <p style={{ margin: '4px 0 0', fontWeight: 600 }}>
                  {documentAsset.original_filename || item.title || 'Document'}
                  <small style={{ marginLeft: '8px', color: 'var(--text-secondary)', fontWeight: 400 }}>
                    ({Math.max(1, Math.round(documentAsset.size_bytes / 1024))} KB)
                  </small>
                </p>
              </div>
              {previewUrl && (
                <a
                  className="button secondary"
                  href={previewUrl}
                  download={documentAsset.original_filename || 'document'}
                  target="_blank"
                  rel="noreferrer"
                >
                  Open file <ExternalLink size={16} />
                </a>
              )}
            </section>
          )}
          {item.summary && (
            <section className="content-section summary-section">
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: '8px' }}>
                <span className="section-label">Summary</span>
                {item.summary_attribution && (
                  <span
                    style={{
                      fontSize: '11px',
                      padding: '2px 8px',
                      borderRadius: '12px',
                      background: (item.summary_attribution.includes('Gemini') || item.summary_attribution.includes('Ollama')) ? '#e0f2fe' : '#f1f5f9',
                      color: (item.summary_attribution.includes('Gemini') || item.summary_attribution.includes('Ollama')) ? '#0369a1' : '#475569',
                      fontWeight: 600,
                    }}
                  >
                    {item.summary_attribution}
                  </span>
                )}
              </div>
              <p>{item.summary}</p>
              {detailedSummary && detailedSummary !== item.summary && (
                <p style={{ marginTop: '10px', fontSize: '15px', color: 'var(--text-secondary)' }}>{detailedSummary}</p>
              )}
            </section>
          )}
          <AISuggestionsPanel item={item} onChanged={() => store.initialize(true)} />
          <MemoryConnectionsPanel itemId={item.id} />
          {item.raw_text && (
            <section className="content-section">
              <span className="section-label">Captured text</span>
              <p className="captured-text">{item.raw_text}</p>
            </section>
          )}
          {item.description && (
            <section className="content-section">
              <span className="section-label">Description</span>
              <p>{item.description}</p>
            </section>
          )}
          {item.notes && (
            <section className="content-section notes-section">
              <span className="section-label">Notes</span>
              <p>{item.notes}</p>
            </section>
          )}
          {item.visual_description && (
            <section className="content-section visual-description" aria-label="Image description">
              <span className="section-label">Image description</span>
              <p>{item.visual_description}</p>
              {Array.isArray(imageAnalysis?.objects) && (
                <small>Objects: {(imageAnalysis.objects as string[]).join(', ')}</small>
              )}
            </section>
          )}
          {item.extracted_text ? (
            <details className="extracted-text" open>
              <summary>Extracted text</summary>
              <p style={{ whiteSpace: 'pre-wrap' }}>{item.extracted_text}</p>
            </details>
          ) : item.type === 'document' && item.processing_status === 'ready' ? (
            <details className="extracted-text" open>
              <summary>Extracted text</summary>
              <p>No readable text could be extracted from this document.</p>
            </details>
          ) : null}
        </article>

        <aside className="detail-aside" aria-label="Item information">
          <section>
            <span className="section-label">Tags</span>
            <div className="item-tags large">
              {item.tags.length ? item.tags.map((tag) => (
                <Link key={tag.id} to={`/?tag=${encodeURIComponent(tag.name)}`}>#{tag.name}</Link>
              )) : <em>None</em>}
            </div>
          </section>
          <section>
            <span className="section-label">Processing</span>
            <div className={`status-row ${item.processing_status}`}>
              <i />
              <span>{item.processing_status}</span>
            </div>
            {item.processing_error && <p className="processing-error">{item.processing_error}</p>}
            {item.processing_status === 'failed' && (
              <button className="retry-processing" type="button" onClick={() => void store.retryProcessing(item.id)}>
                <RefreshCw size={15} /> Retry processing
              </button>
            )}
          </section>
          <section>
            <span className="section-label">AI analysis</span>
            <div className={`status-row ${item.analysis_status}`}><i /><span>{item.analysis_status}</span></div>
            {item.analysis_error ? <p className="processing-error">{item.analysis_error}</p> : null}
            {imageAnalysis?.stages ? (
              <small>
                OCR {imageAnalysis.stages.ocr ?? 'unknown'} | Vision {imageAnalysis.stages.vision ?? 'unknown'}
              </small>
            ) : null}
            {typeof (item.metadata?.enrichment as Record<string, unknown> | undefined)?.provider === 'string' ? (
              <small>{String((item.metadata?.enrichment as Record<string, unknown>).provider)} / {String((item.metadata?.enrichment as Record<string, unknown>).model || 'default')}</small>
            ) : null}
          </section>
          <section className="aside-actions">
            <button type="button" onClick={() => setConfirmation('archive')}>
              {item.is_archived ? <RotateCcw size={17} /> : <Archive size={17} />}
              {item.is_archived ? 'Restore item' : 'Archive item'}
            </button>
            <button
              type="button"
              className="danger"
              onClick={() => setConfirmation('delete')}
            >
              <Trash2 size={17} /> Delete item
            </button>
          </section>
        </aside>
      </div>

      {editing && (
        <div className="dialog-layer" role="presentation" onMouseDown={() => setEditing(false)}>
          <section
            className="edit-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="edit-title"
            onMouseDown={(event) => event.stopPropagation()}
          >
            <header className="dialog-header">
              <h2 id="edit-title">Edit item</h2>
              <button className="icon-button" type="button" onClick={() => setEditing(false)}>
                <X size={20} /><span className="sr-only">Close</span>
              </button>
            </header>
            <form className="capture-form" onSubmit={save}>
              <label className="field"><span>Title</span><input value={title} onChange={(event) => setTitle(event.target.value)} /></label>
              <label className="field"><span>Category</span><select value={categoryId} onChange={(event) => setCategoryId(event.target.value)}><option value="">None</option>{store.categories.map((record) => <option key={record.id} value={record.id}>{record.name}</option>)}</select></label>
              <TagPicker selected={tagNames} available={store.tags} onChange={setTagNames} />
              <label className="field"><span>Notes</span><textarea rows={5} value={notes} onChange={(event) => setNotes(event.target.value)} /></label>
              <footer className="dialog-actions">
                <button className="button secondary" type="button" disabled={busy} onClick={() => setEditing(false)}>Cancel</button>
                <button className="button primary" type="submit" disabled={busy}><Check size={17} /> {busy ? 'Saving' : 'Save'}</button>
              </footer>
            </form>
          </section>
        </div>
      )}
      {confirmation && (
        <ConfirmDialog
          title={confirmation === 'delete'
            ? 'Delete item?'
            : confirmation === 'favorite'
              ? item.is_favorite ? 'Remove favorite?' : 'Add favorite?'
              : item.is_archived ? 'Restore item?' : 'Archive item?'}
          description={confirmation === 'delete'
            ? 'This item will be removed from your library.'
            : confirmation === 'favorite'
              ? `${item.title || 'This item'} will ${item.is_favorite ? 'leave' : 'appear in'} Favorites.`
              : `${item.title || 'This item'} will be ${item.is_archived ? 'restored to the library' : 'moved to Archive'}.`}
          confirmLabel={confirmation === 'delete'
            ? 'Delete'
            : confirmation === 'favorite'
              ? item.is_favorite ? 'Remove favorite' : 'Add favorite'
              : item.is_archived ? 'Restore' : 'Archive'}
          danger={confirmation === 'delete'}
          busy={busy}
          onCancel={() => setConfirmation(null)}
          onConfirm={confirmAction}
        />
      )}
    </div>
  );
}
