import * as DocumentPicker from 'expo-document-picker';
import { File } from 'expo-file-system';
import * as ImageManipulator from 'expo-image-manipulator';
import * as ImagePicker from 'expo-image-picker';
import DocumentScanner, { ResponseType, ScanDocumentResponseStatus } from 'react-native-document-scanner-plugin';

import { api } from '@/lib/api/endpoints';
import { isNetworkError } from '@/lib/api/errors';
import type { UploadResult } from '@/lib/api/types';
import { queueUpload } from '@/lib/offline';

export interface PickedFile {
  uri: string;
  name: string;
  type: string;
}

/** Target size for photos before upload. The backend re-compresses for the portal's 200 KB limit. */
const TARGET_BYTES = 350 * 1024;

function fileSize(uri: string): number {
  try {
    return new File(uri).size ?? 0;
  } catch {
    return 0;
  }
}

/** Resize to at most 1600 px wide JPEG; step down once more if still large. */
export async function compressImage(uri: string): Promise<PickedFile> {
  const attempts: { width: number; compress: number }[] = [
    { width: 1600, compress: 0.7 },
    { width: 1200, compress: 0.55 },
  ];
  let out = uri;
  for (const a of attempts) {
    const ctx = ImageManipulator.ImageManipulator.manipulate(uri);
    ctx.resize({ width: a.width });
    const img = await ctx.renderAsync();
    const saved = await img.saveAsync({ compress: a.compress, format: ImageManipulator.SaveFormat.JPEG });
    out = saved.uri;
    if (fileSize(out) <= TARGET_BYTES) break;
  }
  return { uri: out, name: `document-${Date.now()}.jpg`, type: 'image/jpeg' };
}

/**
 * Take a photo of a document. Prefers the ML Kit document scanner (edge detection and
 * de-skew); falls back to the plain camera if the scanner is unavailable on the device.
 * Returns null if the person cancelled.
 */
export async function captureDocumentPhoto(): Promise<PickedFile | null> {
  let rawUri: string | null = null;
  try {
    const r = await DocumentScanner.scanDocument({
      maxNumDocuments: 1,
      croppedImageQuality: 90,
      responseType: ResponseType.ImageFilePath,
    });
    if (r.status === ScanDocumentResponseStatus.Cancel) return null;
    rawUri = r.scannedImages?.[0] ?? null;
  } catch {
    rawUri = null;
  }
  if (!rawUri) {
    const perm = await ImagePicker.requestCameraPermissionsAsync();
    if (!perm.granted) throw new Error('camera_permission');
    const r = await ImagePicker.launchCameraAsync({ mediaTypes: ['images'], quality: 0.9 });
    if (r.canceled || !r.assets?.[0]) return null;
    rawUri = r.assets[0].uri;
  }
  return compressImage(rawUri.startsWith('file://') ? rawUri : `file://${rawUri}`);
}

/** Pick a PDF (or an image) from the phone. Images are compressed, PDFs sent as they are. */
export async function pickDocumentFile(): Promise<PickedFile | null> {
  const r = await DocumentPicker.getDocumentAsync({
    type: ['application/pdf', 'image/jpeg', 'image/png'],
    copyToCacheDirectory: true,
    multiple: false,
  });
  if (r.canceled || !r.assets?.[0]) return null;
  const a = r.assets[0];
  const mime = a.mimeType ?? (a.name.toLowerCase().endsWith('.pdf') ? 'application/pdf' : 'image/jpeg');
  if (mime.startsWith('image/')) return compressImage(a.uri);
  return { uri: a.uri, name: a.name || 'document.pdf', type: mime };
}

export type UploadOutcome = { kind: 'uploaded'; result: UploadResult } | { kind: 'queued' };

/** Upload now, or put it in the offline outbox if the network is down. */
export async function uploadOrQueue(caseId: string, file: PickedFile, docType?: string, online = true): Promise<UploadOutcome> {
  if (!online) {
    await queueUpload({ case_id: caseId, ...file, doc_type: docType });
    return { kind: 'queued' };
  }
  try {
    const result = await api.uploadDocument(caseId, file, docType);
    return { kind: 'uploaded', result };
  } catch (e) {
    if (isNetworkError(e)) {
      await queueUpload({ case_id: caseId, ...file, doc_type: docType });
      return { kind: 'queued' };
    }
    throw e;
  }
}
