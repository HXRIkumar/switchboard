import { Suspense } from "react";
import { Traces } from "@/components/traces";

export default function Page() {
  return (
    <Suspense>
      <Traces />
    </Suspense>
  );
}
