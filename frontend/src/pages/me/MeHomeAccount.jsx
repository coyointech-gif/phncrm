import React, { useEffect, useState } from "react";
import { custApi } from "../../lib/customerApi";
import { useCustAuth } from "../../lib/customerAuth";
import { NextCollectionCard, LivePickupCard } from "./MeHomeCards";
import { ReviewPrompt } from "../../components/StarRating";

/** Home: the two account cards kept from the old home (Next Collection + Live Tracking). */
export default function MeHomeAccount() {
  const { customer } = useCustAuth();
  const [me, setMe] = useState(null);
  const [upcoming, setUpcoming] = useState(null);
  const [srs, setSrs] = useState([]);
  const locked = (customer?.status || "").toLowerCase() !== "active";
  useEffect(() => {
    custApi.get("/me").then((r) => setMe(r.data)).catch(() => {});
    custApi.get("/me/next-collection-dates").then((r) => setUpcoming(r.data)).catch(() => {});
    custApi.get("/me/service-requests").then((r) => setSrs(Array.isArray(r.data) ? r.data : (r.data?.rows || []))).catch(() => {});
  }, []);
  return (
    <div className="pb-6" data-testid="home-account">
      <ReviewPrompt client={custApi}/>
      <NextCollectionCard me={me} upcoming={upcoming} srs={srs}/>
      <LivePickupCard srs={srs} locked={locked}/>
    </div>
  );
}
