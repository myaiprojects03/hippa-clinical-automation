import { redirect } from "next/navigation";

export default function MockPharmacyIndex() {
  redirect("/mock-pharmacy/login");
}
