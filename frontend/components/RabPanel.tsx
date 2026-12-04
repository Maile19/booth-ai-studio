
import React, { useState, useEffect } from 'react';
import { apiGet } from '@/lib/api';

export const RabPanel = ({ projectId }: { projectId: string }) => {
  const [rab, setRab] = useState<any>(null);
  const [floorType, setFloorType] = useState('carpet');

  useEffect(() => {
    apiGet(`/projects/${projectId}/rab?floor_type=${floorType}`).then(setRab);
  }, [projectId, floorType]);

  if (!rab) return <div>Loading...</div>;

  return (
    <div className="p-4 bg-gray-50 border rounded">
      <h3 className="font-bold">Estimasi RAB</h3>
      <select value={floorType} onChange={(e) => setFloorType(e.target.value)}>
        <option value="carpet">Karpet</option>
        <option value="vinyl">Vinyl</option>
      </select>
      <div className="mt-2">
        {rab.breakdown.map((item: any, i: number) => (
          <div key={i} className="flex justify-between">
            <span>{item.item}</span>
            <span>{item.subtotal.toLocaleString('id-ID', { style: 'currency', currency: 'IDR' })}</span>
          </div>
        ))}
        <div className="border-t mt-2 font-bold">
          Total: {rab.grand_total.toLocaleString('id-ID', { style: 'currency', currency: 'IDR' })}
        </div>
      </div>
    </div>
  );
};
