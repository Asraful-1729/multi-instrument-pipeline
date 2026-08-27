import { useState } from 'react';
import { ActionsPanel } from './components/ActionsPanel';
import { DeadLettersTable } from './components/DeadLettersTable';
import { JoinPanel } from './components/JoinPanel';
import { OverviewStats } from './components/OverviewStats';
import { RunHistoryTable } from './components/RunHistoryTable';

function App() {
  // Bumped by the actions panel after a successful action, so every read
  // view re-fetches without a shared store.
  const [refreshKey, setRefreshKey] = useState(0);

  return (
    <main>
      <h1>Multi-Instrument Pipeline Dashboard</h1>
      <ActionsPanel onActionComplete={() => setRefreshKey((k) => k + 1)} />
      <OverviewStats refreshKey={refreshKey} />
      <JoinPanel refreshKey={refreshKey} />
      <RunHistoryTable refreshKey={refreshKey} />
      <DeadLettersTable refreshKey={refreshKey} />
    </main>
  );
}

export default App;
