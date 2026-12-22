import type { ReactNode } from "react";
import { OwnerNav } from "../../components/OwnerNav.tsx";
import { logOut } from "./actions.ts";

export default function OwnerLayout({ children }: { children: ReactNode }) {
  return (
    <div className="wide">
      <div className="owner">
        <OwnerNav />
        <form action={logOut}>
          <button type="submit" className="link">
            Log out
          </button>
        </form>
      </div>
      {children}
    </div>
  );
}
