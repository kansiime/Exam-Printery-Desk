"use client";
import { Shell } from "@/components/Shell";
import { FieldCopies } from "@/components/FieldCopies";

export default function MyCopiesPage() {
  return <Shell allow={["sales"]}>{() => <FieldCopies />}</Shell>;
}
