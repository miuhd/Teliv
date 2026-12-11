"use client";

// Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
// Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

import { RoadmapPlaceholder } from "@/components/layout/RoadmapPlaceholder";

export default function MetadataPage() {
  return (
    <RoadmapPlaceholder
      title="Metadata Validation"
      subtitle="Automated Schema Drift, Datatype & Precision validation."
      milestone="Upcoming — Phase 2"
      capabilities={[
        "Cross-environment Schema Drift detection (added/removed/renamed columns)",
        "Datatype, length, precision, and scale parity checks",
        "Nullability & constraint regression tracking",
        "Snapshot baseline comparison across releases",
        "DDL contract enforcement before data reconciliation",
        "Phase 2 roadmap module",
      ]}
    />
  );
}
