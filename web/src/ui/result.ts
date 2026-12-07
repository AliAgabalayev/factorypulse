import type { AuditResult, BriefingIncident } from '../api/adapters';
import { ceoReportSheet } from './ceo-report';

export function resultSheet(incident: BriefingIncident, audit: AuditResult, weight: number): string {
  return ceoReportSheet(incident, audit, weight);
}
