import {fireEvent, render, screen} from '@testing-library/react';
import {ApiClientContext} from '../api/apiClientContext.ts';
import type {ApiClient} from '../api/client.ts';
import type {RepositoryOverview} from '../api/types.ts';
import {OverviewPanel} from './OverviewPanel.tsx';

const OVERVIEW: RepositoryOverview = {
  entryPoints: [
    {
      path: 'app/main.py',
      reason: 'Start here.',
      summary: 'Creates the application.',
      summarySource: 'ai',
    },
  ],
  coreFiles: [
    {
      path: 'app/core.py',
      reason: 'Imported by 3 files.',
      summary: 'Defines shared helpers.',
    },
  ],
  architecture: {
    packages: [{id: 'app', name: 'app', fileCount: 1, layer: 0, cyclic: false}],
    edges: [],
    layers: [{depth: 0, name: 'Foundations', packages: ['app']}],
    hasCycles: false,
  },
  areas: [
    {
      id: 'app/main.py',
      name: 'app',
      files: ['app/main.py'],
      summary: '1 file.',
    },
  ],
  tour: [
    {
      path: 'app/main.py',
      reason: 'Start here.',
      summary: 'Creates the application.',
    },
  ],
  categories: [{path: 'app/main.py', category: 'source'}],
};

describe('OverviewPanel', () => {
  it('shows repo guidance and opens the selected file', async () => {
    const onSelectFile = vi.fn();
    const onSelectArea = vi.fn();
    const client = {
      getOverview: vi.fn().mockResolvedValue(OVERVIEW),
    } as unknown as ApiClient;
    render(
      <ApiClientContext value={client}>
        <OverviewPanel
          analysisId="analysis-1"
          onSelectFile={onSelectFile}
          onSelectArea={onSelectArea}
        />
      </ApiClientContext>,
    );

    await screen.findByRole('button', {name: /Start reading tour/});
    expect(screen.getByText('app/main.py')).toBeInTheDocument();
    expect(
      screen.queryByText(/Creates the application/),
    ).not.toBeInTheDocument();
    expect(screen.queryByText(/AI-generated/)).not.toBeInTheDocument();
    expect(screen.getByText('app/core.py')).toBeInTheDocument();
    expect(
      screen.queryByText(/Defines shared helpers/),
    ).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', {name: /Start reading tour/}));
    fireEvent.click(screen.getByRole('button', {name: /app.*1 files/}));

    expect(onSelectFile).toHaveBeenCalledWith('app/main.py');
    expect(onSelectArea).toHaveBeenCalledWith(['app/main.py']);
  });
});
