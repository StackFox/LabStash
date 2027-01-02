'use client';

import { uploadFile, type UploadProgress } from '@/lib/api/upload';
import { deleteUpload } from '@/lib/api/download';
import QRGenerator from './QRGenerator';
import DeleteConfirmDialog from '@/components/DeleteConfirmDialog';
import { useEffect, useRef, useState } from 'react';

const EXPIRY_OPTIONS = [
    { label: '5 minutes', seconds: 5 * 60 },
    { label: '15 minutes', seconds: 15 * 60 },
    { label: '30 minutes', seconds: 30 * 60 },
    { label: '1 hour', seconds: 60 * 60 },
];

const DOWNLOAD_OPTIONS = [1, 3, 5, 10, 25];

function formatCountdown(totalSeconds: number) {
    const hours = Math.floor(totalSeconds / 3600);
    const minutes = Math.floor((totalSeconds % 3600) / 60);
    const seconds = totalSeconds % 60;

    return [hours, minutes, seconds].map((value) => String(value).padStart(2, '0')).join(':');
}

function formatBytes(bytes: number) {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export default function FileUploader() {
    const [files, setFiles] = useState<File[]>([]);
    const [fileId, setFileId] = useState<string | null>(null);
    const [shortCode, setShortCode] = useState<string | null>(null);
    const [expiresAt, setExpiresAt] = useState<number | null>(null);
    const [remainingSeconds, setRemainingSeconds] = useState(0);
    const [expirySeconds, setExpirySeconds] = useState(60 * 60);
    const [maxDownloads, setMaxDownloads] = useState(1);
    const [loading, setLoading] = useState(false);
    const [deleting, setDeleting] = useState(false);
    const [deleteError, setDeleteError] = useState<string | null>(null);
    const [deleted, setDeleted] = useState(false);
    const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false);
    const [dragging, setDragging] = useState(false);
    const [error, setError] = useState(false);
    const [copied, setCopied] = useState(false);
    const [copiedCode, setCopiedCode] = useState(false);
    const [progress, setProgress] = useState<UploadProgress | null>(null);
    const inputRef = useRef<HTMLInputElement>(null);

    const totalSize = files.reduce((sum, f) => sum + f.size, 0);

    const handleFiles = async (selectedFiles: File[]) => {
        if (!selectedFiles.length) return;
        setFiles(selectedFiles);
        setError(false);
        setDeleteError(null);
        setLoading(true);
        setProgress(null);
        try {
            const result = await uploadFile(
                selectedFiles,
                { expirySeconds, maxDownloads },
                (p) => setProgress(p),
            );
            setShortCode(result.short_code);
            setFileId(result.id);
            setExpiresAt(result.expires_at);
        }
        catch { setError(true); }
        finally { setLoading(false); }
    };
    const copy = async () => {
        if (!shortCode) return;
        try {
            await navigator.clipboard.writeText(`${window.location.origin}/d/${shortCode}`);
            setCopied(true);
            window.setTimeout(() => setCopied(false), 2200);
        } catch {
            // Ignore clipboard errors when permission is unavailable.
        }
    };
    const copyCode = async () => {
        if (!shortCode) return;
        try {
            await navigator.clipboard.writeText(shortCode);
            setCopiedCode(true);
            window.setTimeout(() => setCopiedCode(false), 2200);
        } catch {
            // Ignore clipboard errors when permission is unavailable.
        }
    };
    const deleteNow = async () => {
        if (!fileId || deleting) return;
        setConfirmDeleteOpen(true);
    };

    const confirmDelete = async () => {
        if (!fileId || deleting) return;

        setConfirmDeleteOpen(false);
        setDeleting(true);
        setDeleteError(null);
        try {
            await deleteUpload(fileId);
            setExpiresAt(null);
            setRemainingSeconds(0);
            setDeleted(true);
        }
        catch (deleteFailure) {
            setDeleteError(deleteFailure instanceof Error ? deleteFailure.message : 'The upload could not be deleted.');
        }
        finally { setDeleting(false); }
    };
    useEffect(() => {
        if (!expiresAt) return;

        const updateCountdown = () => {
            setRemainingSeconds(Math.max(0, expiresAt - Math.floor(Date.now() / 1000)));
        };

        updateCountdown();
        const timer = window.setInterval(updateCountdown, 1000);
        return () => window.clearInterval(timer);
    }, [expiresAt]);

    const reset = () => {
        if (deleting) return;
        setFiles([]);
        setFileId(null);
        setShortCode(null);
        setExpiresAt(null);
        setRemainingSeconds(0);
        setCopied(false);
        setCopiedCode(false);
        setError(false);
        setProgress(null);
        setDeleting(false);
        setDeleteError(null);
        setConfirmDeleteOpen(false);
        setDeleted(false);
    };

    if (deleted) return <div className="center-card" style={{ margin: '0 auto', textAlign: 'center' }}>
        <div className="status-icon" aria-hidden="true">✓</div>
        <h2>Upload deleted.</h2>
        <p>Your upload is no longer available for download.</p>
        <button className="text-button" type="button" onClick={reset} disabled={deleting}>Upload another file</button>
    </div>;

    if (shortCode && fileId) return <>
        <div className="center-card" style={{ margin: '0 auto', textAlign: 'center' }}>
            <div className="status-icon" aria-hidden="true">✓</div>
            <h2>Ready to share.</h2>
            <p>{files.length} {files.length === 1 ? 'file' : 'files'} uploaded and waiting for download.</p>
            <div className="expiry-notes">
                <div className="expiry-note" role="status" aria-live="polite">
                    <span>Available for</span>
                    <strong>{remainingSeconds > 0 ? formatCountdown(remainingSeconds) : 'Expired'}</strong>
                </div>
                <div className="expiry-note" role="status">
                    <span>Download limit</span>
                    <strong>{maxDownloads} {maxDownloads === 1 ? 'time' : 'times'}</strong>
                </div>
            </div>
            <QRGenerator uploadId={fileId} />
            <p className="eyebrow" style={{ marginBottom: 0 }}>Short code</p>
            <div className="short-code-group">
                <div className="short-code">{shortCode}</div>
                <button className={`small-button ${copiedCode ? 'is-copied' : ''}`} type="button" onClick={copyCode} aria-live="polite">
                    {copiedCode ? <>
                        <span className="copy-check" aria-hidden="true">✓</span> Copied code</> : 'Copy code'}
                </button>
            </div>
            <div className="share-row">
                <code>{`${typeof window !== 'undefined' ? window.location.origin : ''}/d/${shortCode}`}</code>
                <button className={`small-button ${copied ? 'is-copied' : ''}`} type="button" onClick={copy} aria-live="polite">
                    {copied ? <>
                        <span className="copy-check" aria-hidden="true">✓</span> Copied</> : 'Copy link'}
                </button>
            </div>
            <div className="delete-actions">
                <button className="secondary-button delete-action-button" type="button" onClick={deleteNow} disabled={deleting}>
                    Changed your mind? Delete this upload
                </button>
                {deleteError && <p className="form-error" role="alert">{deleteError}</p>}
                <button className="text-button" type="button" onClick={reset} disabled={deleting}>Upload another file</button>
            </div>
        </div>
        <DeleteConfirmDialog open={confirmDeleteOpen} busy={deleting} onCancel={() => setConfirmDeleteOpen(false)} onConfirm={confirmDelete} />
    </>;

    return <div
        className={`upload-zone ${dragging ? 'is-dragging' : ''}`}
        onDragOver={(e) => { e.preventDefault(); setDragging(true); }} onDragLeave={() => setDragging(false)} onDrop={(e) => { e.preventDefault(); setDragging(false); handleFiles(Array.from(e.dataTransfer.files)); }} onClick={() => !loading && inputRef.current?.click()}>
        <input
            ref={inputRef}
            type="file"
            multiple
            hidden
            disabled={loading}
            onChange={(e) => {
                const selected = Array.from(e.currentTarget.files ?? []);
                e.currentTarget.value = '';
                handleFiles(selected);
            }}
        />
        {loading ? <div>
            <div className="upload-icon" aria-hidden="true">…</div>
            <p className="upload-title">Uploading {files.length} {files.length === 1 ? 'file' : 'files'}</p>
            <p className="upload-subtitle">{progress && totalSize > 0
                ? `${formatBytes(progress.loaded)} of ${formatBytes(totalSize)}`
                : 'Keep this tab open for a moment.'}</p>
            {progress && <div className="upload-progress" role="progressbar" aria-valuenow={progress.percent} aria-valuemin={0} aria-valuemax={100}>
                <div className="upload-progress-bar" style={{ width: `${progress.percent}%` }} />
            </div>}
            {progress && <p className="upload-progress-label">{progress.percent}%</p>}
        </div> : <div>
            <div className="upload-icon" aria-hidden="true">↑</div>
            <p className="upload-title">Drop files here</p>
            <p className="upload-subtitle">or choose multiple files from your device</p>
            <div className="upload-options" onClick={(e) => e.stopPropagation()}>
                <label className="upload-option">
                    <span>File expires after</span>
                    <select value={expirySeconds} onChange={(e) => setExpirySeconds(Number(e.target.value))} disabled={loading}>
                        {EXPIRY_OPTIONS.map((option) => <option key={option.seconds} value={option.seconds}>{option.label}</option>)}
                    </select>
                </label>
                <label className="upload-option">
                    <span>Maximum downloads</span>
                    <select value={maxDownloads} onChange={(e) => setMaxDownloads(Number(e.target.value))} disabled={loading}>
                        {DOWNLOAD_OPTIONS.map((option) => <option key={option} value={option}>{option} {option === 1 ? 'time' : 'times'}</option>)}
                    </select>
                </label>
            </div>
            <button className="primary-button" type="button" onClick={(e) => { e.stopPropagation(); inputRef.current?.click(); }}>Upload files</button>
            <p className="upload-limit-note">Maximum 50 MB per file · 500 MB total</p>
            {error &&
                <p className="form-error" style={{ marginTop: 16 }}>That upload didn{"'"}t go through. Try again.</p>}
        </div>}
    </div>;
}
