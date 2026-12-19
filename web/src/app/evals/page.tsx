import { Suspense } from "react";
import { Evals } from "@/components/evals";

export default function Page() {
  return (
    <Suspense>
      <Evals />
    </Suspense>
  );
}
