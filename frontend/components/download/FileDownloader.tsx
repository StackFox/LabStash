'use client';

import { deleteUpload, downloadSingleFile, downloadUpload, listFiles, DownloadApiError } from '@/lib/api/download';
import type { StoredFile } from '@/types/file';
import { useEffect, useRef, useState } from 'react';
import type React from 'react';
import DeleteConfirmDialog from '@/components/DeleteConfirmDialog';

const SHORT_CODE_PATTERN = /^[ABCDEFGHJKMNPQRSTUVWXYZ23456789]{3}(?:-[ABCDEFGHJKMNPQRSTUVWXYZ23456789]{3}){2}$/;

function formatShortCodeInput(raw: string, previousCode = ''): string {
    const trimmed = raw.trim();
    const urlMatch = trimmed.match(/\/d\/([^/?#]+)/i);
    const source = urlMatch?.[1] ?? trimmed;
    const cleaned = source.toUpperCase().replace(/[^A-Z0-9]/g, '').slice(0, 9);

    if (!cleaned) return '';
    if (cleaned.length <= 3) {
        if (cleaned.length === 3 && raw.endsWith('-') && raw.length > previousCode.length) {
            return `${cleaned}-`;
        }
        return cleaned;
    }
    if (cleaned.length <= 6) {
        const grouped = `${cleaned.slice(0, 3)}-${cleaned.slice(3)}`;
        if (cleaned.length === 6 && raw.endsWith('-') && raw.length > previousCode.length) {
            return `${grouped}-`;
        }
        return grouped;
    }
    return `${cleaned.slice(0, 3)}-${cleaned.slice(3, 6)}-${cleaned.slice(6, 9)}`;
}

function formatBytes(bytes: number) {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export default function FileDownloader() {
    const [code, setCode] = useState('');
    const [files, setFiles] = useState<StoredFile[]>([]);
    const [downloadsRemaining, setDownloadsRemaining] = useState<number | null>(null);
    const [maxDownloads, setMaxDownloads] = useState<number | null>(null);
    const [loading, setLoading] = useState(false);
    const [downloading, setDownloading] = useState(false);
    const [downloadingFileId, setDownloadingFileId] = useState<string | null>(null);
    const [uploadId, setUploadId] = useState<string | null>(null);
    const [deleting, setDeleting] = useState(false);
    const [deleteError, setDeleteError] = useState('');
    const [deleted, setDeleted] = useState(false);
    const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false);
    const [deleteSuccessMessage, setDeleteSuccessMessage] = useState('');
    const [errorMessage, setErrorMessage] = useState('');
    const [retryAfter, setRetryAfter] = useState(0);
    const [validationError, setValidationError] = useState(false);
    const operationRef = useRef(0);
    const inputRef = useRef<HTMLInputElement>(null);

    useEffect(() => {
        if (retryAfter <= 0) return;
        const timer = window.setInterval(() => setRetryAfter((seconds) => Math.max(0, seconds - 1)), 1000);
        return () => window.clearInterval(timer);
    }, [retryAfter]);

    const submit = async (event: React.FormEvent<HTMLFormElement>) => {
        event.preventDefault();
        const normalizedCode = code.trim().toUpperCase();

        if (!SHORT_CODE_PATTERN.test(normalizedCode)) {
            setValidationError(true);
            setErrorMessage('');
            setRetryAfter(0);
            inputRef.current?.focus();
            return;
        }

        const operation = ++operationRef.current;
        setLoading(true);
        setFiles([]);
        setUploadId(null);
        setDeleted(false);
        setDeleteError('');
        setErrorMessage('');
        setRetryAfter(0);
        setValidationError(false);

        try {
            const manifest = await listFiles(normalizedCode);
            if (operation !== operationRef.current) return;
            setUploadId(manifest.upload_id ?? null);
            if (!manifest.files.length) {
                setUploadId(null);
                setDownloadsRemaining(null);
                setMaxDownloads(null);
                setErrorMessage('This upload does not contain any files.');
                return;
            }
            setFiles(manifest.files);
            if (typeof manifest.downloads_remaining === 'number') {
                setDownloadsRemaining(Math.max(0, manifest.downloads_remaining));
            }
            if (typeof manifest.max_downloads === 'number') {
                setMaxDownloads(Math.max(0, manifest.max_downloads));
            }
        } catch (error) {
            if (operation !== operationRef.current) return;
            setUploadId(null);
            setDownloadsRemaining(null);
            setMaxDownloads(null);
            if (error instanceof DownloadApiError) {
                setErrorMessage(error.message);
                setRetryAfter(error.retryAfter);
            } else {
                setErrorMessage('We could not reach the download service. Please try again.');
                setRetryAfter(0);
            }
        } finally {
            if (operation === operationRef.current) setLoading(false);
        }
    };

    const downloadAll = async () => {
        const operation = operationRef.current;
        const normalizedCode = code.trim().toUpperCase();
        setDownloading(true);
        setErrorMessage('');
        setRetryAfter(0);
        try {
            await downloadUpload(uploadId ?? normalizedCode, 'labstash-download.zip');
            if (operation !== operationRef.current) return;
            setDownloadsRemaining((remaining) => remaining === null ? remaining : Math.max(0, remaining - 1));
        } catch (error) {
            if (operation !== operationRef.current) return;
            if (error instanceof DownloadApiError) {
                setErrorMessage(error.message);
                setRetryAfter(error.retryAfter);
            } else {
                setErrorMessage('The files could not be downloaded.');
            }
        } finally {
            if (operation === operationRef.current) setDownloading(false);
        }
    };

    const downloadFile = async (file: StoredFile) => {
        if (downloading || downloadingFileId !== null || deleting || downloadsRemaining === 0) return;
        const operation = operationRef.current;
        const normalizedCode = code.trim().toUpperCase();
        setDownloadingFileId(file.file_id);
        setErrorMessage('');
        setRetryAfter(0);
        try {
            await downloadSingleFile(uploadId ?? normalizedCode, file.file_id, file.filename);
            if (operation !== operationRef.current) return;
            setDownloadsRemaining((remaining) => remaining === null ? remaining : Math.max(0, remaining - 1));
        } catch (error) {
            if (operation !== operationRef.current) return;
            if (error instanceof DownloadApiError) {
                setErrorMessage(error.message);
                setRetryAfter(error.retryAfter);
            } else {
                setErrorMessage('The file could not be downloaded.');
            }
        } finally {
            if (operation === operationRef.current) setDownloadingFileId(null);
        }
    };

    const deleteNow = async () => {
        if (downloadsRemaining !== 0 || deleting) return;
        setConfirmDeleteOpen(true);
    };

    const confirmDelete = async () => {
        if (downloadsRemaining !== 0 || deleting) return;

        setConfirmDeleteOpen(false);
        const operation = operationRef.current;
        const identifier = uploadId ?? code.trim().toUpperCase();
        setDeleting(true);
        setDeleteError('');
        try {
            await deleteUpload(identifier);
            if (operation !== operationRef.current) return;
            setFiles([]);
            setUploadId(null);
            setDownloadsRemaining(null);
            setMaxDownloads(null);
            setDeleteSuccessMessage('Upload deleted successfully.');
            setDeleted(true);
        } catch (error) {
            if (operation !== operationRef.current) return;
            setDeleteError(error instanceof Error ? error.message : 'The upload could not be deleted.');
        } finally {
            if (operation === operationRef.current) setDeleting(false);
        }
    };

    const reset = () => {
        if (deleting) return;
        ++operationRef.current;
        setCode('');
        setDownloadingFileId(null);
        setFiles([]);
        setUploadId(null);
        setDownloadsRemaining(null);
        setMaxDownloads(null);
        setErrorMessage('');
        setDeleteError('');
        setDeleteSuccessMessage('');
        setConfirmDeleteOpen(false);
        setRetryAfter(0);
        setValidationError(false);
        setDeleted(false);
    };

    const handleCodeChange = (value: string) => {
        ++operationRef.current;
        setLoading(false);
        setDownloading(false);
        setDownloadingFileId(null);
        setCode(formatShortCodeInput(value, code));
        setValidationError(false);
        setErrorMessage('');
        setDeleteError('');
        setRetryAfter(0);
        setFiles([]);
        setUploadId(null);
        setDownloadsRemaining(null);
        setMaxDownloads(null);
        setDeleted(false);
    };

    const pasteCode = async () => {
        if (deleting) return;
        try {
            const text = await navigator.clipboard?.readText();
            if (text && text.trim()) {
                handleCodeChange(text);
            }
        } catch {
            // Fall back to focusing the input so the user can use native paste.
        }
        inputRef.current?.focus();
    };

    const clearCode = () => {
        if (deleting) return;
        handleCodeChange('');
        inputRef.current?.focus();
    };

    if (deleted) return <>
        <div className="center-card">
            <p className="eyebrow">Upload removed</p>
            <h1>Upload deleted.</h1>
            <p>Your upload is no longer available for download.</p>
            <div className="delete-success-actions">
                <div className="success-toast" role="status" aria-live="polite">✓ {deleteSuccessMessage}</div>
                <button className="text-button" type="button" onClick={reset} disabled={deleting}>Find another upload</button>
            </div>
        </div>
        <DeleteConfirmDialog open={confirmDeleteOpen} busy={deleting} onCancel={() => setConfirmDeleteOpen(false)} onConfirm={confirmDelete} />
    </>;

    const describedByIds = [
        'short-code-hint',
        validationError ? 'short-code-validation-error' : null,
        errorMessage ? 'short-code-api-error' : null,
        deleteError ? 'short-code-delete-error' : null,
    ].filter(Boolean).join(' ');

    return <div className="center-card">
        <p className="eyebrow">Already have a key?</p>
        <h1>Retrieve your files.</h1>
        <p>Enter the short code you were sent to see every file in the upload.</p>
        <form onSubmit={submit}>
            <div className="code-input-group">
                <input
                    ref={inputRef}
                    id="upload-short-code"
                    className="form-input"
                    value={code}
                    onChange={(e) => handleCodeChange(e.target.value)}
                    placeholder="e.g. ABC-234-XYZ"
                    aria-label="Upload short code"
                    aria-describedby={describedByIds}
                    aria-invalid={validationError || Boolean(errorMessage) || Boolean(deleteError)}
                    autoCapitalize="characters"
                    autoComplete="off"
                    autoCorrect="off"
                    spellCheck={false}
                    enterKeyHint="search"
                    disabled={deleting}
                />
                {code ? (
                    <button
                        className="code-input-action"
                        type="button"
                        onClick={clearCode}
                        disabled={deleting}
                        aria-label="Clear short code"
                    >
                        Clear
                    </button>
                ) : (
                    <button
                        className="code-input-action"
                        type="button"
                        onClick={pasteCode}
                        disabled={deleting}
                        aria-label="Paste short code from clipboard"
                    >
                        Paste
                    </button>
                )}
            </div>
            <p id="short-code-hint" className="form-hint">Type the 9-character code or paste a LabStash link.</p>
            {validationError && <p id="short-code-validation-error" className="form-error" role="alert">Enter a valid key in the format ABC-234-XYZ.</p>}
            {errorMessage && <p id="short-code-api-error" className="form-error" role="alert">{errorMessage}{retryAfter > 0 && ` — try again in ${retryAfter}s`}</p>}
            {deleteError && <p id="short-code-delete-error" className="form-error" role="alert">{deleteError}</p>}
            <button className="primary-button full-button" type="submit" disabled={loading || deleting || !code.trim()}>{loading ? 'Finding files…' : 'Find files'}</button>
        </form>
        {files.length > 0 && <div className="retrieved-files" aria-live="polite">
            <div className="retrieved-files-heading">
                <div className="retrieved-files-summary">
                    <span>{files.length} {files.length === 1 ? 'file' : 'files'} found</span>
                    {downloadsRemaining !== null && <span className="downloads-remaining" role="status">
                        {downloadsRemaining} download{downloadsRemaining === 1 ? '' : 's'} remaining{maxDownloads !== null && ` of ${maxDownloads}`}
                    </span>}
                </div>
                <button className="small-button" type="button" onClick={downloadAll} disabled={downloading || downloadingFileId !== null || deleting || downloadsRemaining === 0}>
                    {downloading ? 'Preparing ZIP…' : downloadsRemaining === 0 ? 'Limit reached' : 'Download ZIP'}
                </button>
            </div>
            {files.map((file) => <div className="retrieved-file" key={file.file_id}>
                <div className="file-meta"><strong className="file-name">{file.filename}</strong><span>{formatBytes(file.size_bytes)}</span></div>
                <button
                    className="small-button"
                    type="button"
                    onClick={() => downloadFile(file)}
                    disabled={downloading || downloadingFileId !== null || deleting || downloadsRemaining === 0}
                    aria-label={`Download ${file.filename}`}
                >
                    {downloadingFileId === file.file_id ? 'Downloading…' : downloadsRemaining === 0 ? 'Limit reached' : 'Download'}
                </button>
            </div>)}
            {downloadsRemaining === 0 && <button className="secondary-button full-button delete-action-button" style={{ marginTop: 16 }} type="button" onClick={deleteNow} disabled={deleting}>
                {deleting ? 'Deleting upload…' : 'Delete this upload now'}
            </button>}
        </div>}
        <DeleteConfirmDialog open={confirmDeleteOpen} busy={deleting} onCancel={() => setConfirmDeleteOpen(false)} onConfirm={confirmDelete} />
    </div>;
}
