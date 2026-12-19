import { Suspense } from "react";
import { Inbox } from "@/components/inbox";

export default function Page() {
  return (
    <Suspense>
      <Inbox />
    </Suspense>
  );
}
