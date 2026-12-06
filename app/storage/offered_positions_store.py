from __future__ import annotations

from typing import Any

from app.storage.db import get_connection
from app.services.parse_selection import filter_candidates
from app.storage.notification_eligibility_store import processing_started, processing_unsuccessful, attest_validation


class OfferedPositionsStore:
    def __init__(self, connection: Any | None = None) -> None:
        self.connection = connection or get_connection()

    def close(self) -> None:
        self.connection.close()

    def list_offered_position_documents(
        self,
        *,
        parser_key: str,
        parser_version: str,
    ) -> list[dict[str, Any]]:
        rows = self.connection.execute(
            """
            SELECT
                d.id AS document_id,
                d.document_version_id,
                d.title,
                d.document_date_text,
                d.document_date_iso,
                d.list_scope,
                d.doc_family,
                dv.file_path,
                dv.original_filename,
                dv.sha256,
                s.source_key,
                s.label AS source_label
            FROM documents d
            JOIN document_versions dv
                ON dv.id = d.document_version_id
            JOIN sources s
                ON s.id = d.source_id
            WHERE d.doc_family = 'offered_positions'
            ORDER BY d.id
            """,
            (),
        ).fetchall()
        return filter_candidates(self.connection, rows, parser_key, parser_version)

    def create_parse_run(
        self,
        document_version_id: int,
        parser_key: str,
        parser_version: str,
        started_at: str,
    ) -> int:
        cursor = self.connection.execute(
            """
            INSERT INTO document_parse_runs (
                document_version_id,
                parser_key,
                parser_version,
                status,
                started_at
            )
            VALUES (%s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                document_version_id,
                parser_key,
                parser_version,
                "running",
                started_at,
            ),
        )
        processing_started(self.connection, document_version_id)
        return int(cursor.fetchone()[0])

    def finish_parse_run(
        self,
        parse_run_id: int,
        finished_at: str,
        status: str,
        rows_extracted: int,
        error_message: str | None = None,
    ) -> None:
        self.connection.execute(
            """
            UPDATE document_parse_runs
            SET
                finished_at = %s,
                status = %s,
                rows_extracted = %s,
                error_message = %s
            WHERE id = %s
            """,
            (
                finished_at,
                status,
                rows_extracted,
                error_message,
                parse_run_id,
            ),
        )

        if status != "success":
            processing_unsuccessful(self.connection, parse_run_id, status)

    def clear_offered_positions_for_document(self, document_id: int) -> None:
        from app.services.parse_selection import CURRENT_SELECTION
        if CURRENT_SELECTION.get().selective_historical:
            existing = self.connection.execute(
                'SELECT 1 FROM offered_positions WHERE document_id=%s LIMIT 1', (document_id,)
            ).fetchone()
            if existing:
                raise ValueError('historical_existing_positions_require_reconciliation')
            return
        self.connection.execute(
            """
            UPDATE award_assignments
            SET matched_offered_position_id = NULL
            WHERE matched_offered_position_id IN (
                SELECT id
                FROM offered_positions
                WHERE document_id = %s
            )
            """,
            (document_id,),
        )

        self.connection.execute(
            """
            DELETE FROM offered_positions
            WHERE document_id = %s
            """,
            (document_id,),
        )

    def insert_offered_position(
        self,
        *,
        document_id: int,
        source_type: str,
        body_code: str | None,
        body_name: str | None,
        specialty_code: str | None,
        specialty_name: str | None,
        province: str | None,
        locality: str | None,
        center_code: str | None,
        center_name: str | None,
        position_code: str | None,
        hours_text: str | None,
        hours_value: float | None,
        is_itinerant: bool | None,
        valenciano_required_text: str | None,
        position_type: str | None,
        composition: str | None,
        observations: str | None,
        raw_row_text: str,
    ) -> int:
        from app.services.parse_selection import CURRENT_SELECTION
        availability = 'unknown' if CURRENT_SELECTION.get().selective_historical else 'available'
        cursor = self.connection.execute(
            """
            INSERT INTO offered_positions (
                document_id,
                source_type,
                body_code,
                body_name,
                specialty_code,
                specialty_name,
                province,
                locality,
                center_code,
                center_name,
                position_code,
                hours_text,
                hours_value,
                is_itinerant,
                valenciano_required_text,
                position_type,
                composition,
                observations,
                raw_row_text,
                availability_status
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                document_id,
                source_type,
                body_code,
                body_name,
                specialty_code,
                specialty_name,
                province,
                locality,
                center_code,
                center_name,
                position_code,
                hours_text,
                hours_value,
                is_itinerant,
                valenciano_required_text,
                position_type,
                composition,
                observations,
                raw_row_text,
                availability,
            ),
        )
        return int(cursor.fetchone()[0])

    def mark_document_parsed(self, document_id: int, parsed_at: str) -> None:
        self.connection.execute(
            """
            UPDATE documents
            SET parsed_at = %s
            WHERE id = %s
            """,
            (parsed_at, document_id),
        )
    def attest_validation(self, *, document_id: int, parse_run_id: int) -> None:
        attest_validation(self.connection, document_id, parse_run_id)
