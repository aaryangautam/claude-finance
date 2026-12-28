import { lazy, Suspense } from "react";
import { Route, Routes } from "react-router-dom";
import Layout from "./components/Layout";
import Home from "./pages/Home";
import Transactions from "./pages/Transactions";
import Review from "./pages/Review";

// Chart pages pull in ECharts; load them only when opened so Home and Transactions stay light.
const Budget = lazy(() => import("./pages/Budget"));
const CashFlow = lazy(() => import("./pages/CashFlow"));
const NetWorth = lazy(() => import("./pages/NetWorth"));
const Recurring = lazy(() => import("./pages/Recurring"));
const Goals = lazy(() => import("./pages/Goals"));
const Reviews = lazy(() => import("./pages/Reviews"));
const Investments = lazy(() => import("./pages/Investments"));
const Cards = lazy(() => import("./pages/Cards"));
const Retirement = lazy(() => import("./pages/Retirement"));
const Accounts = lazy(() => import("./pages/Accounts"));
const Ask = lazy(() => import("./pages/Ask"));

const page = (el: JSX.Element) => <Suspense fallback={<p className="muted">Loading…</p>}>{el}</Suspense>;

export default function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Home />} />
        <Route path="transactions" element={<Transactions />} />
        <Route path="review" element={<Review />} />
        <Route path="budget" element={page(<Budget />)} />
        <Route path="cash-flow" element={page(<CashFlow />)} />
        <Route path="net-worth" element={page(<NetWorth />)} />
        <Route path="recurring" element={page(<Recurring />)} />
        <Route path="goals" element={page(<Goals />)} />
        <Route path="reviews" element={page(<Reviews />)} />
        <Route path="investments" element={page(<Investments />)} />
        <Route path="cards" element={page(<Cards />)} />
        <Route path="retirement" element={page(<Retirement />)} />
        <Route path="accounts" element={page(<Accounts />)} />
        <Route path="ask" element={page(<Ask />)} />
        <Route path="*" element={<p className="muted">Page not found.</p>} />
      </Route>
    </Routes>
  );
}
