import React from "react";
import { useParams } from "react-router-dom";
import { BackButton } from "../../../components/BackButton";
import { RxOrderPanel } from "../../../components/care/RxOrderPanel";

/** /me/care/prescription/:rid — quote review / pharmacy choice for any prescription (uploaded or refill). */
export default function MeRxOrder() {
  const { rid } = useParams();
  return (
    <div className="px-4 py-5 font-body pb-24 space-y-4" data-testid="rx-order-page">
      <BackButton fallback="/me/pharmacy" />
      <h1 className="text-xl font-semibold">Prescription order</h1>
      <RxOrderPanel rid={rid} />
    </div>
  );
}
